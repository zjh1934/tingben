package com.tingben.app.core

import android.content.Context
import com.tingben.app.ProduceService
import com.tingben.app.diag.EventLog
import com.tingben.app.engine.NativeEngine
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.RandomAccessFile
import java.security.MessageDigest

// @core-part: Producer
object Producer {
    private val scope = CoroutineScope(Dispatchers.IO + Job())
    private val _state = MutableStateFlow(Progress())
    val state: StateFlow<Progress> = _state
    @Volatile private var busy = false
    @Volatile private var cancelRequested = false
    @Volatile private var queuePaused = false
    /** R407 · 审查 A：让路期间页内心跳别再写「已 583 秒没新动作」——
     *  通知栏改了口径、页内没改，视觉上就是卡死。只给 UI 读，不参与调度。 */
    @Volatile private var yielding = false
    fun isYielding(): Boolean = yielding
    private fun setYielding(v: Boolean) { yielding = v }

    @Volatile private var appCtx: Context? = null
    @Volatile private var current: TaskInfo? = null
    private val _resume = MutableStateFlow<TaskInfo?>(null)
    val resume: StateFlow<TaskInfo?> = _resume

    fun reset() { if (!busy) _state.value = Progress() }
    fun isBusy() = busy

    /**
     * R193 · 点「停止」后 running 立刻变 false，但 busy 要等当前那段推理
     * 收尾完才在 finally 里清（native 一段 1~3 分钟）。这段时间后台还握着
     * work/<id>，删书 / 重新分章不能只看 state.running，否则会删掉正在写的
     * 目录、重建幽灵分段。stop() 把 current 换成 stopped 副本但 bookId 不变，
     * 所以这个判据能完整覆盖收尾窗口。
     */
    fun isBusyForBook(bookId: String): Boolean =
        busy && current?.bookId == bookId

    // R139 · begin() 返回 false 时写在这里，autoResume 读它给 toast，不静默吞掉
    @Volatile var lastStartError: String? = null
        private set
    fun isStopping() = cancelRequested
    /** R368 · 停止标志是全局的，回溯补拼 / 章边界只该被「这本书正在停」拦住。 */
    fun isStoppingBook(bookId: String): Boolean =
        cancelRequested && current?.bookId == bookId

    fun restore(c: Context) {
        appCtx = c.applicationContext
        val raw = TaskResume.active(c) ?: return
        // R403 · 先纠正被误开成整本的档案，再算真实进度；只记一条，不刷屏。
        val t = TaskResume.recoverScope(c, raw)?.also { recovered ->
            TaskResume.save(c, recovered)
            EventLog.log(EventLog.Kind.PIPELINE, "TASK_RECOVER_SCOPE",
                "book=${EventLog.safe(recovered.title)} only=${recovered.only?.size} " +
                    "total=${recovered.total} · 误开的整本已改回上次选章")
        } ?: raw
        val fixed = if (t.phase == "running") t.copy(phase = "interrupted") else t
        TaskResume.save(c, fixed)
        current = fixed
        val real = TaskResume.realProgress(c, fixed)
        val why = TaskResume.invalidationReason(c, fixed)
        _resume.value = fixed.copy(done = real)
        _state.value = Progress(false, "上次中断", real, fixed.total, 0,
            if (t.phase == "blocked")
                "《${fixed.title}》上次没能开始制作；请在首页点「接着做」重试。"
            else if (t.phase == "reconfirm")
                "《${fixed.title}》重新分过章，旧任务不能接着用；请重新选章制作。"
            else if (why != null)
                "上次做到《${fixed.title}》。$why，分段文字还留着，点「接着做」接着做。"
            else
                "上次做到《${fixed.title}》，已做好的块都留着。点「接着做」从这接着跑，不用重算。")
        EventLog.log(EventLog.Kind.PIPELINE, "TASK_RESTORE",
            "book=${EventLog.safe(fixed.title)} phase=${fixed.phase} real=$real/${fixed.total}" +
                (if (why != null) " invalidate=$why" else ""))
    }

    // 软件重新打开时调用：只有「进程被杀 / 崩溃」留下的 interrupted 任务自动接上。
    // 必须在 Activity 可见之后调，不能在 Application.onCreate 里，
    // 否则 Android 12+ 会拦后台启动前台服务。
    fun queueState(c: Context): Pair<Int, Boolean> =
        TaskResume.queueSize(c) to (queuePaused || TaskResume.queuePaused(c))

    // 目录页点「合成音频」：忙时不再拒绝，排进队列；空闲且队列为空时直接开跑。
    fun enqueueOrStart(c: Context, book: Book, only: Set<Int>?, think: Boolean?,
                       config: ProduceConfig): String {
        // R412 · 低电只拦电子书制作：不排队、不启动、不改档案，直接把原因给用户。
        // 先清掉上次残留，免得「排队分支」不调 start() 时把旧原因误报出来。
        lastStartError = null
        BatteryGate.bookBlockReason(c)?.let { why ->
            lastStartError = why
            EventLog.log(EventLog.Kind.PIPELINE, "BOOK_BATTERY_GATE",
                "at=enqueueOrStart · " + BatteryGate.logLine(BatteryGate.snap(c)))
            return why
        }
        val t = TaskInfo(book.id, book.title, only, true, think ?: false,
            0, 0, "queued", "排队中", System.currentTimeMillis(),
            config = config, modeId = ModelStore.currentMode(c).id,
            splitRule = TaskResume.SPLIT_RULE,
            planEpoch = ChapterPlan.epoch(c, book.id))
        val queueEmpty = TaskResume.queue(c).isEmpty()
        // R213 · 暂停标记只用来防「进程重启后自动把停掉的队列跑起来」。
        // 队列已空时它只是上次收尾的残留；用户主动点合成是明确意图，
        // 先清掉再直接开跑，否则会被排进一个暂停队列、点了没反应。
        if (queueEmpty && TaskResume.queuePaused(c)) {
            queuePaused = false
            TaskResume.setQueuePaused(c, false)
        }
        val paused = TaskResume.queuePaused(c) && !queueEmpty
        if (!busy && queueEmpty && !paused) {
            start(c, book, only, true, think, config)
            // R175 · P2-6：队列泵与自动续跑都查了，只有这条直接启动路径漏了。
            // FGS 起不来时 start() 已把任务存成 blocked，这里绝不能再报「开始制作」。
            lastStartError?.let { return it }
            return "开始制作《${book.title}》"
        }
        TaskResume.enqueue(c, t)
        if (!busy && !paused) {
            queuePaused = false
            TaskResume.setQueuePaused(c, false)
            scope.launch { pumpQueue(c.applicationContext) }
        }
        val n = TaskResume.queueSize(c)
        return "《${book.title}》已排到队列第 $n 个" +
            if (paused) "（队列已暂停，点「继续队列」开跑）" else "，做完当前这本自动接着跑"
    }

    private fun pumpQueue(c: Context): String? {
        if (busy || queuePaused || TaskResume.queuePaused(c)) return null
        while (true) {
            val t = TaskResume.queue(c).firstOrNull() ?: return null
            // R138 · 排队项可能是旧口径任务，先按章节表判定能否安全迁移
            if (t.splitRule < TaskResume.SPLIT_RULE) {
                ChapterPlan.resolve(c, BookStore.list(c).find { it.id == t.bookId }
                    ?: return null)
                val rid = ChapterPlan.currentRuleId(c, t.bookId)
                if (rid != TocRules.LEGACY && rid != ChapterPlan.EPUB) return "《${t.title}》分章规则变过，队列暂停，请先在目录页重新分章"
                TaskResume.migrateSplit(c, t.bookId)
            }
            val book = BookStore.list(c).find { it.id == t.bookId }
            if (book == null) {
                TaskResume.dequeue(c, t.bookId)
                EventLog.log(EventLog.Kind.PIPELINE, "QUEUE_SKIP",
                    "书没了 id=${t.bookId.take(8)} · title=${EventLog.safe(t.title)}")
                continue
            }
            val why = TaskResume.autoResumeBlockReason(c, t.copy(phase = "interrupted"))
            if (why != null) {
                queuePaused = true
                TaskResume.setQueuePaused(c, true)
                EventLog.log(EventLog.Kind.PIPELINE, "QUEUE_PAUSE", "reason=$why")
                return "队列已暂停：$why"
            }
            TaskResume.dequeue(c, t.bookId)
            start(c, book, t.only, true, t.think, t.config)
            if (lastStartError != null) {
                // R139 · 前台服务没起来：把这一项放回队列并暂停，
                // 不能因为一次系统限制就把排队任务吞掉。
                TaskResume.enqueue(c, t)
                queuePaused = true
                appCtx?.let { TaskResume.setQueuePaused(it, true) }
                return lastStartError
            }
            return "队列接着做《${t.title}》 · 还剩 ${TaskResume.queueSize(c)} 个"
        }
    }

    /**
     * R284 · 暂停标记只该防「进程重启后自动把停掉的队列跑起来」（R213）。
     * 用户在任务页主动点「接着做」是明确意图，内存态与落盘态要一起清，
     * 否则 pumpQueue 仍被 queuePaused 挡住，排队项永远卡死。
     */
    fun unpauseQueue(c: Context) {
        queuePaused = false
        TaskResume.setQueuePaused(c, false)
    }

    fun resumeQueue(c: Context): String? {
        // R412 · 低电时别先 unpause 再被 start 拦住，留一个「已恢复却不跑」的脏状态。
        BatteryGate.bookBlockReason(c)?.let { why ->
            EventLog.log(EventLog.Kind.PIPELINE, "BOOK_BATTERY_GATE",
                "at=resumeQueue · " + BatteryGate.logLine(BatteryGate.snap(c)))
            return why
        }
        unpauseQueue(c)
        EventLog.log(EventLog.Kind.PIPELINE, "QUEUE_RESUME", "用户恢复队列")
        return pumpQueue(c.applicationContext)
    }

    // R159 · 开软件时的「待处理任务」。
    //
    // 用户实证：「关闭以后重新打开应用，它不一定弹」。查实有四条原因，其中三条
    // 在这里：原来 hasResumable 只放行「真的能自动续跑」的任务，手动停 / 失败 /
    // 模型没齐 / 队列暂停一律返回 null，界面就静默不弹；用户眼里就是「看运气」。
    // 现在改成：只要存在未完成任务就返回，由 PendingTask.action 决定弹窗给什么
    // 出口（自动续跑 / 继续队列 / 去任务页手动处理）。守卫仍留在 autoResume 里，
    // 放宽「看不看得见」不等于放宽「能不能自动跑」。
    enum class ResumeAction { AUTO, QUEUE, VIEW }

    data class PendingTask(
        val task: TaskInfo,
        val action: ResumeAction,
        val label: String,     // 短状态标签，进胶囊，不写成长句解释
        val reason: String?    // 只进日志，不进 UI
    )

    /**
     * R305 · 真机反馈「书明明做完了，一打开软件就发烫」：旧任务记录没落到
     * done 时，开机 pending() 会把它当成意外中断 → AUTO 续跑，TTS 引擎一启动
     * 就全速推理；restore() 还会为它重分整本书、扫全部小块。章级成品已经
     * 覆盖这次勾选的章时，别再自动开跑。只改「要不要自动跑」的判定，
     * 不动任务记录、不拦用户在任务页手动继续或重新勾选重做。
     */
    private fun bookFinishCovered(c: Context, t: TaskInfo): Boolean {
        val playable = try {
            AudioLibrary.chapterSnapshot(c, t.bookId).second
        } catch (_: Throwable) { return false }
        if (playable.isEmpty()) return false
        val only = t.only
        return if (!only.isNullOrEmpty()) playable.containsAll(only)
        else t.total > 0 && t.done >= t.total
    }

    fun pending(c: Context): PendingTask? {
        if (busy) return null
        val paused = TaskResume.queuePaused(c)
        if (paused) queuePaused = true
        val q = TaskResume.queue(c).firstOrNull()
        if (q != null) {
            // R284 · 真机诊断快照：「队列 1 项 · 暂停=true」同时 active 是
            // stopped 385/26678。原实现只要队列非空就返回排队项（done/total 都是 0），
            // 弹窗显示 0/0 块，真正在做的那本被藏掉；主按钮开跑的又是排队项 ——
            // 用户眼里就是「这一章不去合成了」。队列是内部调度，恢复决策以
            // active（有真实断点）为准；自动续跑守卫一条不动。
            val live = TaskResume.active(c)?.takeIf { it.phase != "done" }
                ?.takeIf { BookStore.list(c).any { b -> b.id == it.bookId } }
            if (live != null) {
                val liveWhy = TaskResume.autoResumeBlockReason(c, live)
                val liveLabel = when {
                    live.stage == "已达时长上限" -> "已达时长上限"
                    live.phase == "blocked" -> "没开始成功"
                    live.phase == "stopped" -> "已停止"
                    liveWhy != null -> "待确认"
                    else -> "排队中"
                }
                // 手动停 / 失败 / 规则变过 / 队列暂停：都不自动跑，给「查看任务」，
                // 由用户在任务页点「接着做」（resumeTask）主动续这本。
                return if (paused || liveWhy != null)
                    PendingTask(live, ResumeAction.VIEW, liveLabel,
                        liveWhy ?: "队列已暂停")
                else
                    PendingTask(live, ResumeAction.AUTO, liveLabel, null)
            }
            return if (paused)
                PendingTask(q, ResumeAction.QUEUE, "队列已暂停", "队列已暂停")
            else
                PendingTask(q, ResumeAction.AUTO, "排队中", null)
        }
        val t = TaskResume.active(c) ?: return null
        if (t.phase == "done") return null
        // R305 · 章级成品齐了就别把旧任务当没做完、开机自动重跑一遍。
        if (bookFinishCovered(c, t)) {
            EventLog.log(EventLog.Kind.PIPELINE, "RESUME_SKIP_FINISHED",
                "total=${t.total} done=${t.done}")
            return null
        }
        if (BookStore.list(c).none { it.id == t.bookId }) return null
        val why = TaskResume.autoResumeBlockReason(c, t)
        val label = when {
            t.stage == "已达时长上限" -> "已达时长上限"
            t.phase == "blocked" -> "没开始成功"
            t.phase == "stopped" -> "已停止"
            t.phase == "interrupted" && why == null -> "意外中断"
            why != null -> "待确认"
            else -> "未完成"
        }
        return PendingTask(
            t, if (why == null) ResumeAction.AUTO else ResumeAction.VIEW, label, why)
    }

    /** 兼容旧调用：只把「能自动续跑」的挑出来，口径与 pending 同源，不分家。 */
    fun hasResumable(c: Context): TaskInfo? =
        pending(c)?.takeIf { it.action == ResumeAction.AUTO }?.task

    // 软件重新打开时调用：队列优先（用户要「队列里有任务就自动开始跑」），
    // 没有排队任务才处理崩溃中断的单本续跑。
    // G1 之后只在弹窗里用户点「接着做」时才被调，不再由 ON_RESUME 直接触发。
    fun autoResume(c: Context): String? {
        // R412 · 冷启恢复弹窗点「接着做」也是用户显式发起的电子书请求，同样拦。
        BatteryGate.bookBlockReason(c)?.let { why ->
            EventLog.log(EventLog.Kind.PIPELINE, "BOOK_BATTERY_GATE",
                "at=autoResume · " + BatteryGate.logLine(BatteryGate.snap(c)))
            return why
        }
        lastStartError = null
        if (busy) return null
        if (TaskResume.queuePaused(c)) queuePaused = true
        else {
            val q = pumpQueue(c.applicationContext)
            if (lastStartError != null) return lastStartError
            if (q != null) return q
        }
        val t = TaskResume.active(c) ?: return null
        if (t.phase == "done") return null
        val why = TaskResume.autoResumeBlockReason(c, t)
        if (why != null) {
            EventLog.log(EventLog.Kind.PIPELINE, "TASK_AUTO_RESUME_SKIP",
                "book=${EventLog.safe(t.title)} phase=${t.phase} reason=$why")
            return why
        }
        val book = BookStore.list(c).find { it.id == t.bookId }
            ?: return "这本书已从抽屉删掉，没法续跑"
        start(c, book, t.only, true, t.think, t.config)
        if (lastStartError != null) return lastStartError
        EventLog.log(EventLog.Kind.PIPELINE, "TASK_AUTO_RESUME",
            "book=${EventLog.safe(t.title)} phase=${t.phase} done=${t.done}/${t.total}")
        return "已自动接着上次的《${t.title}》继续制作"
    }

    /**
     * R192 · 删书时若正在制作这本书，立刻停。否则后台协程会往刚
     * deleteRecursively 掉的 work/<id> 重新写盘，重建幽灵目录继续推理。
     * 复用 stop()（它会同步 current / 落 stopped / nativeCancel），
     * 因此会连带把队列置为暂停 —— 如实写进回执，不静默吞掉。
     */
    fun stopIfBook(bookId: String): Boolean {
        if (!busy || current?.bookId != bookId) return false
        stop()
        return true
    }

    fun stop() {
        if (!busy) return
        // 用户点停止 = 暂停整个队列，不是只停当前这一本，
        // 否则停完 finally 又自动接下一个，等于没停。
        queuePaused = true
        appCtx?.let { TaskResume.setQueuePaused(it, true) }
        cancelRequested = true
        // R148 · 1.1.3 日志：点停止后 79 秒才 FGS_FINISH，用户以为「按了没反应」。
        // 取消只在段间检查，而一段推理要 1~3 分钟。先立刻把状态改成已停止，
        // 当前那段跑完直接丢掉（不写盘、不计入进度），不再让用户干等。
        // R362 · 保留 chapterProgress：旧写法用 6 参 Progress(...) 重建状态，
        // 逐章进度被默认空表抹掉，目录页两条进度条一点停止就同时归零。
        // 改成 copy，只改 running / stage / message，done / total / 逐章进度全留着。
        _state.value = _state.value.copy(running = false, stage = "已停止",
            message = "已停止，正在收尾当前这一小段…已做好的都留着")
        // R406 · 审查 P0：书已把 talker 让给远端时，nativeCancel() 没有书内
        // 推理可取消，只会污染进程级 g_cancel，把「正在飞的远端那一条」砍成
        // -5 → 判 RELAY_FAIL → 删请求，正是 R403 用真机日志修过的故障重现。
        if (!SynthArbiter.producerHasYielded()) {
            try { NativeEngine.nativeCancel() } catch (_: Throwable) { }
        } else {
            try { NativeEngine.nativeCancelReset() } catch (_: Throwable) { }
            EventLog.log(EventLog.Kind.PIPELINE, "YIELD_STOP_NO_CANCEL",
                "书在段边界让路中停止 · 不取消远端正在合成的这一条")
        }
        appCtx?.let { c ->
            current?.let { t ->
                val stopped = t.copy(phase = "stopped",
                    stage = _state.value.stage, done = _state.value.done,
                    updatedAt = System.currentTimeMillis())
                // R432 · 先落盘再同步内存：旧顺序先写内存后写盘，进程若在两者之间
                // 被杀，档案仍是 running → restore() 把它转成 interrupted → 冷启动
                // 自动续跑，用户「点了停止」反而被偷偷跑起来。反过来先落盘，中间
                // 被杀档案已是 stopped，内存随进程一起没了，不存在脏态窗口。
                TaskResume.save(c, stopped)
                // 同步内存态：否则 finally 会按 running 再标成 interrupted，
                // 下次开软件就被当成崩溃中断而自动续跑，违背用户主动停止的意图。
                current = stopped
                // R362 · 档案的内存镜像也跟着同步：目录页读 Producer.resume
                // 拿 done / only，不同步就停在启动时的 done=0，暂停后整本条也归零。
                _resume.value = stopped
            }
            ProduceService.stopping(c)
        }
        EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_STOP", "用户点了停止")
    }

    /**
     * R161 · 系统前台服务跑到 6 小时上限（Service.onTimeout）时的统一出口。
     * 与用户点停止共用 stop()，但把 stage 写成可辨识的「已达时长上限」：
     * 下次开软件弹窗显示这个原因，而不是「意外中断」，也不会被当成崩溃
     * 自动续跑（一续跑又会立刻撞上限）。手动停的任务绝不被偷偷跑起来。
     */
    fun onServiceTimeout(c: Context, fgsType: Int) {
        EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_FGS_TIMEOUT",
            "前台服务时长到点，任务安全停下 · fgsType=$fgsType · " +
                "done=${_state.value.done}/${_state.value.total}",
            fields = mapOf("fgsType" to fgsType.toString()))
        if (busy) stop()
        val ctx = appCtx ?: c.applicationContext
        val p = _state.value
        current?.let { t ->
            val fixed = t.copy(phase = "stopped", stage = "已达时长上限",
                done = p.done, updatedAt = System.currentTimeMillis())
            current = fixed
            TaskResume.save(ctx, fixed)
            _resume.value = fixed
        }
        _state.value = p.copy(running = false, stage = "已达时长上限",
            message = "已到系统本次运行时长上限，安全停在 ${p.done}/${p.total} 块，做好的都留着。")
    }

    /**
     * R368 · 真机日志：点停止后 FGS_FINISH 写成 done=6/656，实际已做到 61 段。
     * 根因是调用处把 wavs.size（拼接用的「文件个数」）当已完成段数：章音频
     * 覆盖的 55 段只算 1 个文件，本轮新做 5 段就成了 6。进度真值一直由 emit
     * 按累计段号维护在 _state.done 里，这里一律以它为准，调用方传什么都忽略。
     */
    private fun halted(ignoredDone: Int, total: Int, failed: Int): Progress {
        val done = _state.value.done.coerceIn(0, total.coerceAtLeast(0))
        // R432 · 停机出口必须把逐章表一起带过去。旧写法这里 new Progress(...) 不带
        // chapterProgress，_state 被换成空表；下次 start() 的 prior.chapterProgress
        // 就是空表，开局三帧全空 → 目录页转圈钉回第一章、下球退化成单球哨兵。
        // 八处停机出口都走 halted()，这里补上就等于八处同源。
        return Progress(false, "已停止", done, total, failed,
            "已停在 $done/$total 段，已做好的都留着。点「接着做」从这接着跑。",
            chapterProgress = _state.value.chapterProgress)
    }

    fun hasProgress(c: Context, bookId: String, only: Set<Int>?) =
        AnnCache.hasProgress(c, bookId, only)

    fun clearProgress(c: Context, bookId: String, only: Set<Int>?) {
        AnnCache.clear(AnnCache.dirFor(c, bookId, only))
        val saved = TaskResume.byBook(c, bookId)
        if (saved != null || current?.bookId == bookId) {
            current = null; _resume.value = null
        }
        TaskResume.remove(c, bookId)
        EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_RESET", "清空这本书的进度，从头重做")
    }

    fun start(c: Context, book: Book, onlyChapters: Set<Int>? = null,
              directRead: Boolean = false, thinkOverride: Boolean? = null,
              config: ProduceConfig = ProduceConfig()) {
        // R412 · 唯一兜底闸：所有电子书制作路径最终都过 start()。拦在 busy=true
        // 之前，绝不写 TaskResume.save / 不启 FGS / 不碰已做段；pumpQueue 会把
        // 排队项放回并暂停，电够了点「继续队列」即可，断点数据一条不丢。
        BatteryGate.bookBlockReason(c)?.let { why ->
            lastStartError = why
            EventLog.log(EventLog.Kind.PIPELINE, "BOOK_BATTERY_GATE",
                "at=start · " + BatteryGate.logLine(BatteryGate.snap(c)))
            return
        }
        if (busy) return
        busy = true
        cancelRequested = false
        appCtx = c.applicationContext
        val thinkOn = thinkOverride ?: false
        // R414 · 1.1.66 真机实证：点「继续」后 FGS_READY 先画 0/0，要等 19 秒
        // （切分 8s + 音色 2s + 身份 7s + 语气 1s）才回到 203/26678，用户眼里
        // 就是「从头跑了」。停止 / 冷启恢复后的 _state 本来就带着真实 done/total
        // 与逐章进度，start() 却硬清零重建。这里从旧状态带出真值，开局即是明账。
        // R417 · 真值必须先于「建档案」取：旧顺序先 save 一份 0/0 的 TaskInfo，
        // 开局窗口里遇上覆盖更新 / 强杀，档案真值就断在这几毫秒上。
        val prior = _state.value
        val seedDone = prior.done.coerceAtLeast(0)
        val seedTotal = prior.total.coerceAtLeast(0)
        current = TaskInfo(book.id, book.title, onlyChapters, true, thinkOn,
            seedTotal, seedDone, "running", "正在准备", System.currentTimeMillis(),
            config = config, modeId = ModelStore.currentMode(c).id,
            splitRule = TaskResume.SPLIT_RULE,
            planEpoch = ChapterPlan.epoch(c, book.id))
        appCtx?.let { TaskResume.save(it, current!!) }
        _resume.value = current
        // R441 · 1.1.79 真机日志实证：这帧的 seedDone 取自 TaskResume.realProgress
        // （粗口径点货，271），十几秒后 run() 扫盘按段逐个算出的 restoredDone
        // 是 268，浮窗先报 271 再掉回 268，用户说「连不上、不知道去合成哪里」。
        // 这里不再把粗口径写成「已续上 N/Total 段」的精确承诺，改成明确的
        // 暂态文案；精确数字与「从第几段接着做」由扫盘那帧一次给准。
        // seedDone 仍原样进 TaskInfo / FGS（R414/R417 真值链一条不动）。
        _state.value = Progress(true, "正在准备", seedDone, seedTotal, 0,
            if (seedDone > 0 && seedTotal > 0)
                "正在核对断点，接着往下做…" else "正在启动…",
            chapterProgress = prior.chapterProgress)
        try { NativeEngine.nativeCancelReset() } catch (_: Throwable) { }
        // R406 · 幂等复位：上一轮若因让路中断/异常收尾，仲裁器可能还停在
        // producerYielded=true，会让后续远端 awaitProducerYield 秒回、书被永久挡住。
        SynthArbiter.markProducerResumed()
        AnnCache.cleanup(AnnCache.dirFor(c, book.id, onlyChapters))
        EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_MODE",
            "直接朗读" +
                " · think=" + thinkOn +
                " · " + (onlyChapters?.let { "选中 ${it.size} 章" } ?: "整本") +
                " · 本次预设=" + config.summarySafe())
        ProduceService.activityOf(c)?.let { act ->
            if (android.os.Build.VERSION.SDK_INT >= 33 &&
                act.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) !=
                android.content.pm.PackageManager.PERMISSION_GRANTED) {
                runCatching {
                    act.requestPermissions(
                        arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 7001)
                    EventLog.log(EventLog.Kind.PIPELINE, "FGS_NOTIF_PERMISSION",
                        "已向用户申请 POST_NOTIFICATIONS（拒绝不影响制作）")
                }
            }
        }
        // R451 · 配置门控必须在 startForegroundService 之前（详见 blockStart 注释）。
        // 与 run() 里同一份 synthesisBlockReason 同源；run() 保留二次守卫，
        // 防协程起来后配置被改动，那段路径由 ProduceService.finish 的早退防线兜住。
        ModelStore.synthesisBlockReason(c)?.let { why ->
            blockStart(c, why)
            return
        }
        if (!NativeEngine.isAvailable()) {
            blockStart(c, NativeEngine.shortReason())
            return
        }
        // R139 · 前台服务起不来就别开协程：没有 FGS 的进程随时被杀，
        // 断点会留在半途，界面却一直显示「正在制作」。停在「没开始」并说清原因。
        if (!ProduceService.begin(c, book.title, seedDone, seedTotal)) {
            val why = "系统没让制作服务启动，任务没有开始；回到软件前台再点一次开始"
            // R175 · 系统限制不是「用户手动停」，也不该被 finally 误标中断
            blockStart(c, why, "PRODUCE_FGS_BLOCKED")
            return
        }
        lastStartError = null
        scope.launch {
            try {
                run(c, book, onlyChapters, true, thinkOverride, config)
            } catch (t: Throwable) {
                if (t !is kotlinx.coroutines.CancellationException) {
                    EventLog.log(EventLog.Kind.CRASH, "PRODUCE_EXCEPTION", t.message ?: "")
                    // R416 · R414/R415 立的规矩「一个状态只能有一个真值源」：
                    // 旧写法把 _state 清成 0/0，下一轮 start() 的 prior 就是 0/0，
                    // 断点续跑开局又归零；finally 还会拿这个 0 去写 FGS_FINISH。
                    // 与 halted() 同源，一律以当前 _state 的 done/total 为准。
                    val p0 = _state.value
                    _state.value = Progress(false, "出错了", p0.done, p0.total, 0,
                        "制作中断：" + (t.message ?: "")).copy(chapterProgress = p0.chapterProgress)
                    markInterrupted("出错中断")
                }
            } finally {
                busy = false
                if (current?.phase == "running") {
                    val s = _state.value.stage
                    markInterrupted(if (s in listOf("没完成", "出错了", "已停止")) s else "中断")
                }
                val p = _state.value
                ProduceService.finish(c.applicationContext, p.stage, p.done, p.total)
                // 只有真正「完成」才自动接下一个；停止 / 报错 / 存储不足一律停在原地，
                // 队列保留但暂停，不自动跳过、不无限重试。
                if (p.stage == "完成" || current?.phase == "done") {
                    if (!queuePaused && !TaskResume.queuePaused(c.applicationContext))
                        scope.launch { pumpQueue(c.applicationContext) }
                } else {
                    queuePaused = true
                    TaskResume.setQueuePaused(c.applicationContext, true)
                    EventLog.log(EventLog.Kind.PIPELINE, "QUEUE_PAUSE",
                        "stage=${p.stage} 没正常完成，队列停在原地")
                }
            }
        }
    }

    /**
     * R175 · P2-5「没开始的配置失败被记成意外中断」根治。
     *
     * 原来 run() 里 native 不可用 / 模型没齐 / 没有可制作文字 / 模型加载失败
     * 都只设 _state 后 return，current.phase 仍是 "running"；finally 于是
     * finally 把它标成「意外中断」。而 autoResumeBlockReason 的 stage 黑名单只有
     * 没完成/出错了/已停止，不含「中断」；模型齐全时 synthesisBlockReason 与
     * invalidationReason 都返回 null → pending() 给 AUTO → 开软件自动续跑、
     * 再次早退、再次记中断，循环往复，弹窗还写着「意外中断」。
     * 现在显式落 blocked 阶段并说清原因，finally 不再碰它。
     */
    /**
     * R451 · 1.1.86 真机日志实证：点「接着做」连崩三次。
     * 根因是 start() 先 ProduceService.begin()（startForegroundService），
     * 配置门控却放在 scope.launch { run() } 里面；base 模式没导入参考音频时
     * 12ms 内 abortBeforeStart → finally → finish() → stopService()，服务还没
     * onStartCommand/startForeground 就被撤销，Android 17 直接抛
     * ForegroundServiceDidNotStartInTimeException。
     *
     * 配置性门控一律前移到 begin() 之前走本函数：不启 FGS、不 launch 协程，
     * 与 finally 同源地留真值 / 暂停队列 / 落 blocked，口径一字不改。
     */
    private fun blockStart(c: Context, reason: String, crashTag: String? = null) {
        lastStartError = reason
        busy = false
        cancelRequested = false
        abortBeforeStart(reason)
        queuePaused = true
        TaskResume.setQueuePaused(c.applicationContext, true)
        EventLog.log(EventLog.Kind.PIPELINE, "QUEUE_PAUSE",
            "stage=没开始 没正常完成，队列停在原地")
        if (crashTag != null) EventLog.log(EventLog.Kind.CRASH, crashTag, reason)
    }

    private fun abortBeforeStart(msg: String, stage: String = "没开始") {
        // R416 · 旧写法把 _state 与 TaskResume 档案都写成 0/0：配置失败只是
        // 「这次没跑起来」，不是「之前做的段没了」。续跑时模型临时缺件会把
        // 已做好的 203/26678 从档案里抹掉，下一轮 start() 只能从 0 开局。
        // phase/stage 仍按 R175 落 blocked，断链循环照旧防住；只留真值。
        val kept = _state.value
        _state.value = Progress(false, stage, kept.done, kept.total, 0, msg).copy(chapterProgress = kept.chapterProgress)
        val t = current ?: return
        // R432 · 用户已经点过停止 / 任务已完成或待重认：异常早退不许把 phase 改写成
        // blocked，也不许把「已停止」吞掉。旧写法无条件覆盖，停止后恰好撞上模型
        // 缺件早退时，档案变 blocked，弹窗文案与自动续跑守卫全按错的态决策。
        if (t.phase == "stopped" || t.phase == "done" || t.phase == "reconfirm") {
            _state.value = kept.copy(running = false)
            EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_ABORT_GUARDED",
                "phase=${t.phase} · 异常早退不覆盖用户已停止的任务")
            return
        }
        val blocked = t.copy(phase = "blocked", stage = stage,
            done = kept.done, total = kept.total,
            updatedAt = System.currentTimeMillis())
        current = blocked
        appCtx?.let { TaskResume.save(it, blocked) }
        _resume.value = blocked
        EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_BLOCKED", "$stage：$msg")
    }

    private fun markInterrupted(stage: String) {
        val c = appCtx ?: return
        val t = current ?: return
        // R432 · 「手动停止绝不自动续跑」的最后一道闸：catch / finally 都可能
        // 在用户点停止之后才走到这里，旧写法无条件把 phase 改写成 interrupted，
        // 冷启动 restore() 就把它当崩溃中断自动跑起来，暂停后继续全乱。
        // 已停止 / 没开始成功 / 待重认 / 已完成 一律不覆盖。
        if (t.phase in setOf("stopped", "blocked", "reconfirm", "done")) return
        val fixed = t.copy(phase = "interrupted", stage = stage,
            done = _state.value.done, total = _state.value.total.coerceAtLeast(t.total),
            updatedAt = System.currentTimeMillis())
        current = fixed
        TaskResume.save(c, fixed)
        _resume.value = fixed.copy(done = TaskResume.realProgress(c, fixed))
    }

    /**
     * R176 · 长书落盘 / 通知节流。
     *
     * 原来每段 emit 都全量重写 tasks.json 与任务清单：AtomicJson.write 内部还要
     * 读旧文件、写 .bak、写 .part、rename，一段就是十来次文件操作；9000 段的
     * 6 小时书累计几万次 IO，外加 9000 次 nm.notify。长书后段明显变慢、耗电。
     *
     * 现在 1.5 秒落一次盘、1.5 秒刷一次通知；阶段切换与收尾强制落一次。
     * 断点不丢：已落盘 WAV 才是进度真值（TaskResume.realProgress 按磁盘重算），
     * tasks.json 的 done 只影响文案，进程被硬杀时最多滞后 1.5 秒。
     * 内存态 _state / current 仍每段更新，界面与进度条完全不受节流影响。
     */
    private const val PERSIST_INTERVAL_MS = 1500L
    private var lastPersistMs = 0L
    private var lastNotifyMs = 0L

    private fun persistTick(force: Boolean) {
        val c = appCtx ?: return
        val t = current ?: return
        val now = System.currentTimeMillis()
        if (!force && now - lastPersistMs < PERSIST_INTERVAL_MS) return
        TaskResume.save(c, t)
        lastPersistMs = now
    }

    /** R183 · 把毫秒说成人能估量的「X 小时 Y 分 / X 分」，不给假精确。 */
    private fun formatEta(ms: Long): String {
        val min = (ms / 60000L).coerceAtLeast(1L)
        return if (min >= 60L) "${min / 60L} 小时 ${min % 60L} 分" else "$min 分"
    }

    /**
     * R183 · 制作前就能说清「这次设置和已做好的段不一样，会重做」。
     * 判据与 run() 里两处作废逻辑同源：mode_stamp / produce_stamp 任一变了，
     * 或从未写过 stamp 但已有 wav（老数据）。只数有效 wav，不读正文。
     */
    fun voiceCacheSummary(c: Context, bookId: String, only: Set<Int>?,
                          config: ProduceConfig = ProduceConfig()): VoiceCache.Summary = try {
        val work = AnnCache.dirFor(c, bookId, only)
        val key = VoiceCache.keyOf(Prefs.voiceStamp(c),
            TaskResume.expectedModeStamp(c), config.audioStamp())
        VoiceCache.summary(work, key)
    } catch (_: Throwable) { VoiceCache.Summary(0, 0, 0, 0L) }

    // R445 · 没带逐章表的 emit 一律沿用上一帧真值。旧写法默认 emptyMap()，
    // 手工删段 / 收尾等分支一发就把 chapterProgress 清成空表，目录页
    // makingChapter 立刻兜底回第 1 章；与下面的二次计数叠加就是「续跑跳章」。
    // 用非空参数的默认值取上一帧，函数体里 for / isNotEmpty 仍可直接遍历，
    // 具名调用也全保留（rc #350 真编译抓到可空参数在函数体里裸用报 e:）。
    // R454 · 界面锚点唯一写口。14:56 真机日志：主循环在补 97~100 段，
    // 界面却把「正在制作第 153 章 / 正在往下做 / 转圈」钉在 153 章 0/52。
    // 只改 busySeg，其余帧一律沿用，避免每 2~3 分钟多一条进度噪声。
    private fun markBusy(seg: Int) {
        val prev = _state.value.busySeg
        if (prev == seg) return
        _state.value = _state.value.copy(busySeg = seg)
        // R455 · 只读对账点：界面锚点与主循环真动手的段写在一条日志里。
        // 与 TTS_INPUT 同频（每段一次、只在 !skip 分支），不额外刷屏；
        // 下一份真机日志可直接比对「顶部第 N 段 / 转圈格」与 TTS_INPUT 段号。
        // 不含正文、书名、音色原文，只留段号与上一锚点。
        EventLog.log(EventLog.Kind.PIPELINE, "SEG_ANCHOR",
            "界面锚点=段 ${seg + 1} · 上一段=${if (prev >= 0) (prev + 1).toString() else "-"}",
            level = EventLog.Level.TRACE,
            fields = mapOf("seg" to (seg + 1).toString(), "src" to "anchor"))
    }

    private fun emit(stage: String, done: Int, total: Int, failed: Int, msg: String,
                     out: String? = null,
                     chapterProgress: Map<Int, Float> = _state.value.chapterProgress,
                     // R454 · 与 R445 同款：没带的帧沿用上一帧真值，不制造
                     // 第二份「界面以为在做哪段」。只有主循环真动手的帧传新值。
                     busySeg: Int = _state.value.busySeg) {
        _state.value = Progress(true, stage, done, total, failed, msg, out,
            chapterProgress, busySeg)
        val c = appCtx
        val t = current
        // t 是 copy 之前的旧对象，拿它比 stage 能准确识别「刚换了阶段」
        val stageChanged = t?.stage != stage
        if (c != null && t != null && t.phase == "running") {
            val up = t.copy(total = total, done = done, stage = stage,
                updatedAt = System.currentTimeMillis())
            current = up
            persistTick(force = stageChanged)
        }
        val now = System.currentTimeMillis()
        // R414 · 下球口径改成「最靠前未完成章」，不再取章号最大章。
        // 1.1.66 真机续跑实证：R413 把逐章基线生成了全表 338 章，旧写法取到
        // 最后一章的 0f → bottom=0，而当时第 4 章已经做了 81%。另外旧哨兵
        // -1f 原样传下去会记成 bottom=-100（4/4 次启动必现，共 22 帧）。
        // 全表无未完成章 = 全做完给 1f；空表 = 真值还没算出来，保持 -1f
        // 单球哨兵（不画下球），R415 不再装作「这章 0%」。R413 扫盘那条
        // emit 带着非空表进来，下球立刻是当前章真实百分比。
        var chPct = -1f
        var chIdx = Int.MAX_VALUE
        for ((k, v) in chapterProgress) {
            if (v < 1f && k < chIdx) { chIdx = k; chPct = v }
        }
        if (chPct < 0f && chapterProgress.isNotEmpty()) chPct = 1f
        // R255 · 上球真机反馈「不更新」：浮窗刷新从通知节流里拆出来，每段必刷。
        // 通知仍按 stage 切换 / 1.5s 节流，互不拖累。
        // R414 · total<=0 是启动瞬间的占位帧，不画不记，免得日志里出现 0/0。
        if (total > 0) appCtx?.let { ctx ->
            ProduceService.overlay(ctx.applicationContext, done, total, chPct)
        }
        if (stageChanged || now - lastNotifyMs >= PERSIST_INTERVAL_MS) {
            appCtx?.let { ctx ->
                ProduceService.update(ctx.applicationContext, stage, done, total,
                    msg, chPct)
            }
            lastNotifyMs = now
        }
    }

    private fun run(c: Context, book: Book, only: Set<Int>?, direct: Boolean,
                    thinkOverride: Boolean? = null, config: ProduceConfig = ProduceConfig()) {
        // R176 · 每个任务重新计时，别让上一任务的节流窗口吃掉本次首帧
        lastPersistMs = 0L
        lastNotifyMs = 0L
        // R417 · 1.1.69 真机 13:55:36.997：run() 里第一句「正在分章」硬写
        // 0/0，把 start() 刚带出来的 205/26678 覆盖掉了；后面 R415 那句
        // 「seedState = _state.value」读到的就是这个被清掉的 0，于是开局
        // 仍归零 7 秒（13:55:44.086 才补回 205）。R415 修的是另一处硬 0，
        // 没盖住这一帧。这里把恢复态先留一份，开局三帧（分章 / seed /
        // R413 扫盘）全部从它取，done/total/逐章表口径一致。
        val openingTruth = _state.value
        if (!NativeEngine.isAvailable()) {
            abortBeforeStart(NativeEngine.shortReason())
            return
        }
        ModelStore.synthesisBlockReason(c)?.let { reason ->
            abortBeforeStart(reason)
            return
        }
        val tk = ModelStore.modeFile(c, ModelStore.currentMode(c))
        val tok = ModelStore.tokenizer(c)
        val miss = mutableListOf<String>()
        if (tk == null) miss.add("模式主文件")
        if (tok == null) miss.add("共用底座（12Hz）")
        if (miss.isNotEmpty()) {
            abortBeforeStart("还差：" + miss.joinToString("、") + "。去模型页导入。")
            return
        }

        emit("正在分章", openingTruth.done, openingTruth.total, 0,
            "正在把这本书切成能读的小块…",
            chapterProgress = openingTruth.chapterProgress)
        val text = BookStore.read(c, book)
        // R138 · 制作运行也用落盘章节表，保证与目录页、断点校验同一套章号
        val (chapters, allChunks) = ChapterPlan.resolve(c, book, text)
        val chunks = if (only == null) allChunks else allChunks.filter { it.chapter in only }
        if (chunks.isEmpty()) {
            abortBeforeStart("这本书没有可制作的文字")
            return
        }
        val thinkOn = thinkOverride ?: false
        val work = AnnCache.dirFor(c, book.id, only)
        // R219 · 记下这批分段用的粒度；续跑时若代际不同，绝不复按段号用旧段
        try {
            work.mkdirs()
            File(work, "split_stamp.txt").writeText(TextSplitter.SPLIT_EPOCH.toString())
        } catch (_: Throwable) { }
        EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_CONFIG",
            "chunks=${chunks.size} · 预设=" + config.summarySafe())
        EventLog.resetEngine()

        val gateFails = 0
        val stats = mutableListOf<TextSplitter.Stats>()
        val segChapter = mutableListOf<Int>()
        val annotated = chunks.flatMap { ch ->
            val (segs, s) = Annotator.directWithStats(ch.text)
            stats.add(s)
            repeat(segs.size) { segChapter.add(ch.chapter) }
            segs
        }
        EventLog.log(EventLog.Kind.PIPELINE, "SPLIT_STATS",
            "${chunks.size} 块 → ${annotated.size} 段 · 只在标点/段落边界断 · " +
                "字符硬切 0 · 句段边界 ${stats.sumOf { it.sentenceCuts }} · " +
                "次级边界 ${stats.sumOf { it.softCuts }} · " +
                "超长整句保留 ${stats.sumOf { it.oversize }} · " +
                "最长 ${stats.maxOfOrNull { it.longest } ?: 0} 字 · " +
                "原文 ${stats.sumOf { it.charsIn }} 字 拼回 ${stats.sumOf { it.charsOut }} 字" +
                (if (stats.sumOf { it.charsIn } == stats.sumOf { it.charsOut }) " · 逐字无损" else " · ⚠️字数不一致"))
        EventLog.log(EventLog.Kind.PIPELINE, "DIRECT_READ",
            "${chunks.size} 块跳过分段，切成 ${annotated.size} 段直接朗读")
        try {
            val sc = JSONArray()
            segChapter.forEach { sc.put(it) }
            AtomicJson.write(File(work, "seg_chapters.json"), sc.toString())
            val ct = JSONArray()
            chapters.forEach { ch ->
                ct.put(JSONObject().put("index", ch.index).put("title", ch.title))
            }
            AtomicJson.write(File(work, "chapters.json"), ct.toString())
            // R140 · 批次 D：启用 segmap。之前 writeMap 全工程零调用、readMap 恒 null，
            // 看台 / 剩余段数 / verdict 全都走「按已落盘最大序号 + total」的兜底推算。
            // 现在把本次计划段一次性落盘，UI 拿到的是真值而不是猜的。
            // wavName 与 Producer 合成循环里的命名严格一致（direct_%04d.wav）。
            SegPlan.writeMap(work, annotated.mapIndexed { i, a ->
                SegMeta(i, i, 0, null, a.text.take(200), a.speaker, a.instruct,
                    String.format("direct_%04d.wav", i))
            })
            SegPlan.lastWriteError?.let { UiErrors.storage(it, null) }
        } catch (t: Throwable) {
            UiErrors.storage("分段计划没写进磁盘，看台会改用兜底推算", t)
        }
        // R415 · R414 漏网：1.1.66 真机 11:39:45.668 还有一帧
        // `done=0 total=26678`，夹在 start() 的 seed 帧与 R413 扫盘帧之间 9 秒，
        // 用户眼里仍是「点继续 → 归零 → 再补回」。这一 emit 以前硬写 0 且不带
        // 逐章进度；现在从 start() 留下的恢复态带真值，开局三段口径一致。
        // 注意：不把 R413 扫盘提前——VoiceCache.switchTo 会搬动散段文件，
        // 扫盘必须在它之后读盘，否则 pending / 认领份数会算错（真风险，不碰）。
        val seedState = _state.value
        val seedDone = seedState.done.coerceIn(0, annotated.size)
        emit("正在生成声音", seedDone, annotated.size, gateFails,
            if (seedDone > 0) "已续上 $seedDone/${annotated.size} 段，正在准备…"
            else "音频模型正在把文字读出来…",
            chapterProgress = seedState.chapterProgress)

        val knobs = Prefs.ttsKnobs(c)
        val globalVoice = Prefs.voiceDescription(c)
        val voiceStamp = Prefs.voiceStamp(c)
        val modeStamp = TaskResume.expectedModeStamp(c)
        val presetStamp = config.audioStamp()

        // R185 · 原来这里有三段「stamp 一变就把 work 根下所有 wav 删光」的逻辑。
        // 用户经常调音色，一次保存调优就把几小时的成果全抹了（真机日志
        // MODE_INVALIDATE 作废 9 段、real 从 9/88 掉回 1/88）。现在改成按
        // 音色指纹分套归档：旧套搬到 _voice_{key}/ 留着，目标套搬回根目录。
        // 三个 stamp 文件照旧写，TaskResume 的失效判据继续有效，但不再删文件。
        val cacheKey = VoiceCache.keyOf(voiceStamp, modeStamp, presetStamp)
        // R448 · 换套归因：真机出现过「参数看着没变却从一套换到另一套」
        // （12:47 634a5ca4ce0c → 12:52 8ee64fbb7773），旧日志只有套号，
        // 反推不出是哪个输入抖了。换套前把主键的每个输入与参考音频元数据
        // 摆一行，下次一眼定位；判定链一字不动。
        val prevKey = try {
            File(work, "voice_cache_key.txt").takeIf { it.isFile }
                ?.readText()?.trim()?.take(8) ?: "-"
        } catch (_: Throwable) { "-" }
        EventLog.log(EventLog.Kind.PIPELINE, "VOICE_CACHE_DIFF",
            "voice=${voiceStamp.take(8)} mode=${modeStamp.take(8)} " +
                "preset=${presetStamp.take(8)} ref=${VoiceRef.fingerprint(c).take(8)} " +
                "refMtime=${VoiceRef.file(c).lastModified()} prev=$prevKey",
            level = EventLog.Level.TRACE, fields = mapOf("src" to "voicekey"))
        // R453 · 1.1.88 真机日志实证：00:46 用户保存调音台 → 00:48 点继续，
        // mode stamp 抖成 2f6955b2、开新套 e67b4759；之后一路做到 214/1960。
        // 09:40 用户只是再点「继续」，mode 抖回 e192aab0、算出旧套 74a6d2c1，
        // VoiceCache 判「切回用过的设置」→ 先删根目录 47 个散段再搬回 23 份，
        // RESUME_TARGET 当场 seed=214 扫盘=93 差=121、首段退回 94，几小时白做。
        // 根因是 modeStamp 含 speaker/cvStyle/refText，写回路径会在用户没动
        // 调音台时抖出不同值，而换套判定只认 key 不认「用户有没有主动改音色」。
        // 护栏：key 文件已存在、voice/preset stamp 与上次同源、且调音台保存
        // 代数没变（老包没这个文件时同样放行）→ 判 stamp 抖动，只把套标签
        // 更新为当前值，根目录成果一段不搬、不删；用户真保存过调音台
        // （代数 +1）就照 R220 正常换套，按新参数做剩下的段。
        val prevFullKey = try {
            File(work, "voice_cache_key.txt").takeIf { it.isFile }
                ?.readText()?.trim() ?: ""
        } catch (_: Throwable) { "" }
        val seqFile = File(work, "voice_commit_seq.txt")
        val seqNow = Prefs.voiceCommitSeq(c)
        val seqLast = try {
            seqFile.takeIf { it.isFile }?.readText()?.trim()?.toLongOrNull()
        } catch (_: Throwable) { null }
        val oldVoiceStamp = try {
            File(work, "voice_stamp.txt").takeIf { it.isFile }?.readText()?.trim() ?: ""
        } catch (_: Throwable) { "" }
        val oldPresetStamp = try {
            File(work, "produce_stamp.txt").takeIf { it.isFile }?.readText()?.trim() ?: ""
        } catch (_: Throwable) { "" }
        val holdVoiceCache = prevFullKey.isNotEmpty() && prevFullKey != cacheKey &&
            (seqLast == null || seqLast == seqNow) &&
            oldVoiceStamp == voiceStamp && oldPresetStamp == presetStamp
        if (holdVoiceCache) {
            try { File(work, "voice_cache_key.txt").writeText(cacheKey) } catch (_: Throwable) { }
            EventLog.log(EventLog.Kind.PIPELINE, "VOICE_CACHE_HOLD",
                "套=$prevFullKey→$cacheKey · 调音台保存代数未变、音色与预设未变 · " +
                    "判为 stamp 抖动，沿用当前套成果不搬不删")
        }
        try { seqFile.writeText(seqNow.toString()) } catch (_: Throwable) { }
        val sw = VoiceCache.switchTo(work, cacheKey)
        // R368 · 「认领 N 段」只数根目录散段；章音频固化、小块按 R361 删掉后
        // 这里是 0 或本轮新做的几段，真机日志写成「认领 5 段」让人以为前面
        // 55 段丢了，还有一轮干脆因 0/0 整条不写。改成说清口径、每轮留一条。
        EventLog.log(EventLog.Kind.PIPELINE, "VOICE_CACHE_SWITCH",
            "音色套=$cacheKey · 旧套留档 ${sw.archived} 段 · 散段认领 ${sw.restored} 份" +
                "（章音频覆盖的段不在这里重复计）" +
                " · 已做好的不重做，后面按新参数继续（切回原设置可还原）")
        try { File(work, "voice_stamp.txt").writeText(voiceStamp) } catch (_: Throwable) { }
        try { File(work, "mode_stamp.txt").writeText(modeStamp) } catch (_: Throwable) { }
        try { File(work, "produce_stamp.txt").writeText(presetStamp) } catch (_: Throwable) { }

        // R166 · 括号里那句关于目标语言取值的说明是写给我看的开发依据，
        // 混进运行时日志只会让每行拖一句解释；依据留在 ParamSpec / 官方文档。
        EventLog.log(EventLog.Kind.ENGINE, "VOICE_MODE",
            "${SynthInput.label(c)} · 指纹=$voiceStamp · seed=${knobs.seed}" +
                " · temp=${knobs.temperature} · lang=chinese")
        EventLog.log(EventLog.Kind.PIPELINE, "PRESET_APPLIED",
            config.summarySafe() + " · 指纹=" + presetStamp)

        // R405 · var：让路时会释放 talker 给远端，整批排空后再加载回来。
        var ttsHandle = try {
            NativeEngine.ttsLoadGated(tk!!.absolutePath, tok!!.absolutePath, null)
        } catch (t: Throwable) {
            abortBeforeStart("音频模型加载失败：" + (t.message ?: ""))
            return
        }
        if (ttsHandle == 0L) {
            abortBeforeStart("音频模型打不开，请确认两个文件都导入了")
            return
        }
        try {
            SynthInput.prepare(c, ttsHandle)
        } catch (t: Throwable) {
            try { NativeEngine.ttsFreeGated(ttsHandle) } catch (_: Throwable) { }
            abortBeforeStart(t.message ?: "模式输入没准备好")
            return
        }

        val nonVerbalOn = Prefs.nonVerbal(c)
        var strippedTotal = 0
        // R235 · 开跑前只做统计与日志，不再把整本的 instruct 一次性拼好。
        // 身份层 / 风格层 / 拟声 / 采样参数都挪到逐段循环里现读现算：
        // 制作过程中在调音台改了设置，下一段就按新配置念，不必整本停了重来。
        annotated.forEach { ann ->
            val base = if (nonVerbalOn) NonVerbal.apply(ann) else ann
            val built = VoiceProfile.buildWithReport(globalVoice, config.styleInstruct(), base.instruct)
            strippedTotal += built.second
        }
        val toSpeak = annotated
        EventLog.log(EventLog.Kind.ENGINE, "VOICE_IDENTITY",
            "身份层=${if (globalVoice.isBlank()) "默认锚点" else "自定义"} · " +
                    "版本=$INSTRUCT_TEMPLATE_VERSION · " +
                    "seed=${knobs.seed} · ${annotated.size} 段")
        if (strippedTotal > 0) EventLog.log(EventLog.Kind.PIPELINE, "INSTRUCT_SANITIZED",
            "从 $strippedTotal 处导演指令里剥掉音色身份词；身份由固定层提供，不再逐段重造")
        if (nonVerbalOn) {
            val hits = NonVerbal.count(annotated)
            EventLog.log(EventLog.Kind.PIPELINE, "NONVERBAL",
                "命中 $hits/${annotated.size} 段，只增强导演指令，正文未改")
        }

        // R346 · 章成品状态必须「实时」：开跑时这份快照不含运行中目录页手动
        // 「拼接并转码」刚固化的章，不刷新就会把已拼好、小块已清的章当成
        // 还没做，带着残留重做标记把整章小块又合成一遍，主循环卡在旧章不往前走。
        // R457 · 制作侧「这一章做完了吗」与 UI 侧分家，是整条链路的病根。
        // 目录页 shownChapterDone / AudioOps.ensureChapterAudios / 收尾条全按
        // AudioLibrary 的章成品认「已完成」，唯独这里的 covered / chapterSealed /
        // chapterRedoLeft / RESUME_TARGET 只认 work/chapter_done.json。而
        // VoiceCache.switchTo 把 chapter_done.json 当 sidecar 归档、切回时只搬回
        // 目标套那一份，当前制作范围的章登记会整段丢失：12-20 16:22 真机日志
        // 「成品音频 3 条」、06:11 CHAPTER_M4A_OK ch=151 且 CLEAN 清掉 47 块，
        // 开局 CHAPTER_COVERED_STATE 却只有 ch=150 一条 → 151 章的段 covered=false
        // 被当成新段重做（TTS_INPUT 段 101 src=new），界面展开已完成章的小块、
        // 圈圈钉在已完成章、进度与发烫一起回来。
        // 开局把 AudioLibrary 的真章级成品补进 covered 集合，制作侧与 UI 侧
        // 从此认同一份「已完成」。只补真有章成品的章，绝不猜、不写回、
        // 不改 VoiceCache 切套语义、不碰 R444 半成品章判定。
        // 成品库只在开局扫一次：主循环每段要刷新 chapter_done.json，但绝不每段扫库，
        // 否则 1960 段 × 成品目录扫描本身就是发热源。
        val reconciledChapters: Map<Int, File> = try {
            val base = AudioTree.readDone(work)
            val out = LinkedHashMap<Int, File>()
            for (ci in segChapter.filter { it >= 0 }.toSet()) {
                val old = base[ci]
                if (old != null && old.isFile && old.length() > 44) continue
                val item = AudioLibrary.chapterOnlyFor(c, book.id, ci) ?: continue
                if (item.file.isFile && item.file.length() > 44) out[ci] = item.file
            }
            out
        } catch (_: Throwable) { emptyMap() }
        if (reconciledChapters.isNotEmpty()) {
            EventLog.log(EventLog.Kind.PIPELINE, "CHAPTER_DONE_RECONCILE",
                "制作侧章状态补齐 ${reconciledChapters.size} 章 · " +
                    "章成品在「我的音频」里、chapter_done 没登记",
                fields = mapOf("src" to "reconcile"))
        }
        // R346 原语义保留：读盘失败沿用旧快照，绝不把 covered 抹掉触发整章重做。
        // 每段只叠加开局那份成品库缓存，运行中目录页手动拼章仍由 readDone 认出来。
        fun loadDoneChapters(prev: Map<Int, File>): Map<Int, File> = try {
            val cur = AudioTree.readDone(work).toMutableMap()
            reconciledChapters.forEach { (ci, f) ->
                if (cur[ci]?.let { it.isFile && it.length() > 44 } != true) cur[ci] = f
            }
            cur
        } catch (_: Throwable) { prev }
        var doneChapterFiles: Map<Int, File> = loadDoneChapters(emptyMap())
        // R444 · 用户 01:34 两张真机截图 + 「跳章制作太难受，必须解决掉」：
        // 第 5 章 61/82 停住、第 6 章 0/33 转圈。根因是主循环 covered 只看
        //「章音频文件在不在」，不校验那份章音频当初拼了几段——只拼了 61 块
        // 的半成品章照样把整章剩余段全部跳过，章边界 chapterSealed 也认它完成，
        // makingChapter 就跳到下一章。R438 等了三轮的 `拼S计划P` 实证不再等：
        // 这里改成运行时用磁盘真值自证，判据只对「确定缺段」的章生效。
        //  ① 有 R437 元数据：segments < planned 才是半成品（精确）；
        //  ② 旧记录无元数据：只有「散 wav 部分残留」（0 < have < need）才认，
        //     完整章删光小块 / 保留全部小块 / 强杀残留整章小块 都不进集合，
        //     不会让已做好的章被整章重做。need 扣掉 SegDrops 手工删的段。
        // 判据命中后 covered / chapterSealed / already 才失效，别的算法一字不动。
        val chapterSegsAtStart = LinkedHashMap<Int, MutableList<Int>>()
        segChapter.forEachIndexed { idx, ch ->
            chapterSegsAtStart.getOrPut(ch) { mutableListOf() }.add(idx)
        }
        val dropSnap = SegDrops.snapshot(c, book.id)
        val dropText = { i: Int -> annotated[i].text.take(200) }
        val dropWav = { i: Int -> String.format("direct_%04d.wav", i) }
        val doneMetaAtStart = try { AudioTree.readDoneMeta(work) }
            catch (_: Throwable) { emptyMap() }
        val incompleteChapters = mutableSetOf<Int>()
        val incompleteDetail = mutableListOf<String>()
        for ((ci, f) in doneChapterFiles) {
            if (!f.isFile || f.length() <= 44) continue
            val segs = chapterSegsAtStart[ci].orEmpty()
            val need = segs.count { j ->
                !SegDrops.matches(dropSnap, dropWav(j), dropText(j)) }
            val have = segs.count { j ->
                !SegDrops.matches(dropSnap, dropWav(j), dropText(j)) &&
                    File(work, dropWav(j)).let { it.isFile && it.length() > 44 } }
            val m = doneMetaAtStart[ci]
            val bad = if (m != null && m.planned > 0) m.segments < m.planned
                      else have > 0 && have < need
            if (bad) incompleteChapters.add(ci)
            incompleteDetail.add("ch=${ci + 1}:" +
                (m?.let { "拼${it.segments}/计划${it.planned}" } ?: "旧记录") +
                "/散$have/需$need" + if (bad) "/半成品" else "/完整")
        }
        EventLog.log(EventLog.Kind.PIPELINE, "CHAPTER_INCOMPLETE_TRACE",
            "半成品章数=${incompleteChapters.size} · " +
                (incompleteDetail.take(12).joinToString(" ")),
            level = EventLog.Level.TRACE, fields = mapOf("src" to "start"))
        val usedDoneChapters = mutableSetOf<Int>()
        val wavs = mutableListOf<File>()
        var synthFails = 0
        // R157 · 只有真合成的段才算参数；跳过段不碰它（见循环里的 TTS_SKIP）。
        // 声明成可空并在用时兜底重算，任何意外路径都不会拿到空指令。
        var lastParams: SynthInput.Params? = null
        val gapBytes = ((config.gapMs.coerceIn(0, 5000) * 48) / 2) * 2
        val segStartBytes = mutableListOf<Long>()
        var cursorBytes = 0L
        val perChapterTotal = segChapter.groupingBy { it }.eachCount()
        val perChapterDone = mutableMapOf<Int, Int>()
        // R233 · 一次读入「用户删掉的段」，循环与拼章共用，不逐段读盘。
        // R444 · dropSnap / dropText / dropWav 已上移到开局半成品章判定处共用一份。
        // R235 · 开跑时先读一次「段级重做」标记，空间预算把这些段算进待合成
        val redoAtStart = SegPlan.pending(work)
        // R413 · 真机实证：关闭 / 更新后再续跑，第一章已拼好转码完、实际在第二章
        // 做了一半，目录页转圈却还钉在第一章第一个灰格子。根因是 chapterProgress
        // 是纯内存态：start() 把它重置成空表，开局这条 emit 也没传，ChapterHub 的
        // makingChapter 遍历空表就兜底到第 0 章。这里在算 pending 的同一次扫盘里
        // 按 segChapter 归出「逐章已完成段数」，作为 emit 的初始进度，并作为
        // perChapterDone 的起点 —— 后续 chapterSnapshot 才不会把已完成章从表里抹掉。
        val doneByChapter = mutableMapOf<Int, Int>()
        // R445 · 开局已算作「完成」的段号留一份位图：主循环里重做 / 新合成
        // 收尾要按段推进逐章完成数，这些段不能再 +1，否则重复计数。
        val countedAtStart = BooleanArray(annotated.size)
        // R440 · 开局就把「哪几章被章音频覆盖、各覆盖几段」按章记下来。
        // R437 把同样的诊断挂在 flushSkip 里，但那条要攒够 500 段或点停止
        // 才刷；真机日志（1.1.79 / 22:34 点继续、22:38 制作中导出）里
        // CHAPTER_COVERED_SKIP 一条都没有，恰恰因为用户没点停止。
        // 这里只记数，不碰 covered / skip / chapterSealed 任何判定。
        val coveredByChapterAtStart = mutableMapOf<Int, Int>()
        // R414 · 已经固化成章音频的章，段被章成品覆盖、小块已删，不能进增量
        // 计数：1.1.66 真机第一段做完后当前章被 putAll 灌满 → clamp 到 1f →
        // 下球永远 100%。它们由 restoredChapter 直接标 1f，UI 磁盘真值也认。
        // R444 · 半成品章不再算「已固化」：restoredChapter / chapterSnapshot
        // 对它们改用真实散 wav 比例，makingChapter 才不会跳过这一章。
        // 进度回到真值（缺的段确实没做），不是倒退。
        val sealedChapters = doneChapterFiles.keys.toSet() - incompleteChapters
        var pending = 0
        // R441 · 用户说的「不知道去合成哪里」：扫盘本来就在逐段判待做，
        // 顺手记下第一个待合成段与它所属章，让通知 / 运行日志一次说清
        // 「从第 N 段（第 M 章）接着做」。只记数，不改 pending 算法。
        var firstPendingSeg = -1
        var firstPendingChapter = -1
        // R449 · 1.1.84 真机日志实证：03:30 续跑写「首段=291」，第一条 TTS_INPUT
        // 却是「段 282」；04:14 写「首段=295」，实做「段 277」。根因是
        // firstPendingSeg 的 !hasWav 把 redo.json 里未消费的「段级重做」排除了，
        // 主循环却因 redoSeg 从更靠前的标记段重新合成。进度真值
        //（pending / restoredDone）一字不动，这里另记一份「主循环真正动手的
        // 第一段 + 重做待办」，只用于诊断与通知，把「说 295 做 277」说清楚。
        var firstRedoSeg = -1
        var redoWorkCount = 0
        for (i in 0 until toSpeak.size) {
            val wavName = dropWav(i)
            val dropped = SegDrops.matches(dropSnap, wavName, dropText(i))
            val hasWav = File(work, wavName).let { it.exists() && it.length() > 44 }
            val ci = segChapter.getOrElse(i) { -1 }
            val covered = ci >= 0 && ci !in incompleteChapters &&
                doneChapterFiles[ci]
                    ?.let { it.isFile && it.length() > 44 } == true
            val redo = "seg:$i" in redoAtStart
            // R449 · 与主循环 redoSeg 同口径：未手工删除、且这一章没固化成章音频。
            // 开局 mergedThisRun 为空，sealedChapters 就是 chapterSealed 的开局态。
            // 已固化章的孤儿标记由 R346 清理，不在这里算「会动手的段」。
            if (redo && !dropped && ci !in sealedChapters) {
                redoWorkCount++
                if (firstRedoSeg < 0) firstRedoSeg = i
            }
            // R440 · 与主循环 1299 行同口径（章文件在、散 wav 不在）记一份
            // 开局覆盖账，只记数，不改 pending / restoredDone 任何算法。
            if (!dropped && !hasWav && covered) {
                coveredByChapterAtStart[ci] = (coveredByChapterAtStart[ci] ?: 0) + 1
            }
            // 与旧 count{} 完全同语义：删掉 / 已有 WAV 都不算待做；重做标记优先；
            // 否则看这一章是不是已经固化成章音频。
            if (!dropped && !hasWav && (redo || !covered)) {
                if (firstPendingSeg < 0) {
                    firstPendingSeg = i
                    firstPendingChapter = ci
                }
                pending++
            } else if (!dropped && ci >= 0 && ci !in sealedChapters) {
                doneByChapter[ci] = (doneByChapter[ci] ?: 0) + 1
                countedAtStart[i] = true
            }
        }
        // R440 · 开局即写，不等 flushSkip。格式与 r438 复刻的
        // ch=N:跳X/拼S计划P 一致：拼入块数 < 计划块数才是半成品章音频，
        // 旧记录无元数据一律照实标，不猜、不下结论。
        if (coveredByChapterAtStart.isNotEmpty()) {
            val meta = try { AudioTree.readDoneMeta(work) }
                catch (_: Throwable) { emptyMap() }
            val detail = coveredByChapterAtStart.toSortedMap().entries.joinToString(" ") { (ch, cnt) ->
                val m = meta[ch]
                "ch=${ch + 1}:跳$cnt" +
                    (if (m != null) "/拼${m.segments}计划${m.planned}" else "/旧记录无元数据")
            }
            EventLog.log(EventLog.Kind.PIPELINE, "CHAPTER_COVERED_STATE",
                "开局章音频覆盖 ${coveredByChapterAtStart.values.sum()} 段 · $detail",
                level = EventLog.Level.TRACE, fields = mapOf("src" to "start"))
        }
        perChapterDone.putAll(doneByChapter)
        val restoredChapter = perChapterTotal.mapValues { (ch, total) ->
            if (ch in sealedChapters) 1f
            else ((doneByChapter[ch] ?: 0).toFloat() /
                total.coerceAtLeast(1).toFloat()).coerceIn(0f, 1f)
        }
        // R368 · 续跑开局先把进度设到真实已完成段数。旧写法 emit(0) 之后靠
        // 循环里「跳过已有段」逐段把 0 补回 N：真机日志 100ms 内刷 26/36/55/60
        // 条 OVERLAY_PCT，浮窗与通知从 0 一路跳到 N 再慢下来，诊断日志被
        // O(N) 条进度噪声撑到 700KB+，bottom 那条还因 covered 只记一次而各轮
        // 口径不一。开局一次到位，跳过段不再逐条上报。
        val restoredDone = (toSpeak.size - pending).coerceIn(0, toSpeak.size)
        // R441 · 真机日志「连不上、不知道去合成哪里」的直接回答：把扫盘算出的
        // 第一个待合成段与所属章写进通知与运行日志，并留一条只读对账，
        // 把 seed（粗口径）/ 扫盘（精口径）/ 首段三者摆在一起，下一轮就能
        // 坐实 1.1.79 里 271−268=3 的差来自哪。数值与判定链一条不动。
        val targetSeg = firstPendingSeg + 1
        val targetChapter = firstPendingChapter + 1
        // R449 · 主循环真正会动手的第一段 = min(第一个待合成新段, 第一个重做段)。
        // 只用于诊断与通知，不参与 pending / restoredDone / 逐章完成数。
        val firstWorkSeg = listOf(firstPendingSeg, firstRedoSeg)
            .filter { it >= 0 }.minOrNull() ?: -1
        val firstWorkChapter = if (firstWorkSeg >= 0)
            segChapter.getOrElse(firstWorkSeg) { -1 } else -1
        val redoDiag = if (redoWorkCount > 0)
            " · 实起段=${if (firstWorkSeg >= 0) firstWorkSeg + 1 else targetSeg}" +
                " 实起章=${if (firstWorkChapter >= 0) firstWorkChapter + 1 else targetChapter}" +
                " 重做待办=$redoWorkCount 最靠前重做段=${firstRedoSeg + 1}"
        else ""
        val seedForDiag = current?.done ?: -1
        EventLog.log(EventLog.Kind.PIPELINE, "RESUME_TARGET",
            "seed=$seedForDiag 扫盘=$restoredDone 差=${seedForDiag - restoredDone} · " +
                "首段=$targetSeg 章=$targetChapter · " +
                "覆盖跳过=${coveredByChapterAtStart.values.sum()}" + redoDiag,
            level = EventLog.Level.TRACE, fields = mapOf("src" to "reconcile"))
        // R453 · 连带可观测性：09:40 那次点继续把 214 段成果删成 93 段，
        // 主循环从第 94 段按每段 2~3 分钟全速重算 121 段，手机烫、格子
        // 长时间转圈、数字爬得极慢，用户看着就是「一直转圈没往前推进」。
        // 根修在上面 VOICE_CACHE_HOLD；这里只做一件事：真出现大幅倒退时
        // 立刻留 WARN 并把话写进通知，不再让人对着转圈干等。不动判定链、
        // 不动格子派生、不动推理节奏，避免越修越多。
        val regression = seedForDiag - restoredDone
        if (regression >= 10) {
            EventLog.log(EventLog.Kind.PIPELINE, "RESUME_REGRESSION",
                "续跑起点从第 $targetSeg 段重做 · 比上次记录少 $regression 段 · " +
                    "这一段会按序重算，耗时与发热来自这里",
                level = EventLog.Level.WARN, fields = mapOf("src" to "reconcile"))
        }
        // R448 · 续跑开局只读对账：段号≡文件名、段表长度≡本次分段总数、
        // 已固化章登记的块数≡该章计划段数。只记 WARN，不拦制作、不删文件，
        // 让「续跑音频节错位」下次能在日志里自证，而不是靠听感猜。
        try {
            val resumeMap = SegPlan.readMap(work)
            val planByChapter = segChapter.groupingBy { it }.eachCount()
            val bad = mutableListOf<String>()
            if (resumeMap != null && resumeMap.size != toSpeak.size)
                bad.add("segmap=${resumeMap.size}/plan=${toSpeak.size}")
            if (resumeMap != null) {
                val k = resumeMap.indexOfFirst { m ->
                    m.seg in 0 until toSpeak.size && m.wavName != dropWav(m.seg)
                }
                if (k >= 0) bad.add("wavName@$k")
            }
            AudioTree.readDoneMeta(work).forEach { (ch, meta) ->
                val plan = planByChapter[ch] ?: -1
                if (meta.planned > 0 && plan >= 0 && meta.planned != plan)
                    bad.add("ch${ch + 1}:登记${meta.planned}/计划$plan")
                if (meta.segments > meta.planned)
                    bad.add("ch${ch + 1}:拼${meta.segments}>计划${meta.planned}")
            }
            if (bad.isNotEmpty())
                EventLog.log(EventLog.Kind.PIPELINE, "RESUME_INTEGRITY_FAIL",
                    bad.joinToString(" · "), level = EventLog.Level.WARN,
                    fields = mapOf("src" to "reconcile"))
        } catch (_: Throwable) { }
        if (restoredDone > 0 || restoredChapter.values.any { it > 0f }) {
            val target = if (firstPendingSeg >= 0 && firstPendingChapter >= 0)
                "，从第 $targetSeg 段（第 $targetChapter 章）接着做"
                else "，接着往下做"
            // R449 · 有未消费的段级重做时，主循环会先补做这些段（可能比
            // targetSeg 更靠前）。通知别只报「从第 N 段接着做」，否则用户
            // 看到第一条日志在重做更靠前的段，会以为续跑把成果冲掉了。
            val redoNote = if (redoWorkCount > 0)
                "；另有 $redoWorkCount 段标记重做，先补做（最靠前第 ${firstRedoSeg + 1} 段）"
            else ""
            val head = "已续上 $restoredDone/${annotated.size} 段$target"
            // R453 · 大幅倒退时把「少了多少段、要按序重算」说在通知里，
            // 用户不必对着一直转圈的格子猜是不是又坏了。
            val regressionNote = if (regression >= 10)
                "；比上次少 $regression 段，这段会按序重算" else ""
            emit("正在生成声音", restoredDone, annotated.size, gateFails,
                head + redoNote + regressionNote,
                chapterProgress = restoredChapter)
        }
        val sample = (0 until toSpeak.size).mapNotNull { i ->
            File(work, String.format("direct_%04d.wav", i))
                .takeIf { it.exists() && it.length() > 44 }?.length()
        }
        // R148 · 三处修正（1.1.3 日志实证：free=0 误判，103 章全本被直接拒掉）
        //  ① 可用空间改读 filesDir：诊断日志用它读到 273GB；work 子目录若
        //     mkdirs 失败（见 bucket 修复），usableSpace 会返回 0
        //  ② 单段兜底从「60 秒」改成「12 秒」，且不再「分段 + 合并」双算；
        //     原算法 9137 段估出 61GB，实际远不需要
        //  ③ 真不够也不一刀切拒绝：算出预算段数，做到哪算哪，停时明确说
        //     「已做 N 段，清出空间后继续」，已生成的段全留着
        val segBytes = if (sample.isNotEmpty()) sample.average().toLong()
                       else 24_000L * 2L * 12L
        val freeBytes = try { c.filesDir.usableSpace } catch (_: Throwable) { 0L }
        val headroom = 16L * 1024 * 1024
        // 查不到可用空间就放行，绝不因为「查不到」拒绝制作
        val budgetBytes = if (freeBytes > 0L) maxOf(0L, freeBytes - headroom)
                          else Long.MAX_VALUE
        val estimateBytes = pending.toLong() * segBytes + headroom
        val budgetSegs = if (budgetBytes == Long.MAX_VALUE) Int.MAX_VALUE
                         else (budgetBytes / maxOf(1L, segBytes)).toInt()
        if (estimateBytes > budgetBytes) {
            EventLog.log(EventLog.Kind.PIPELINE, "STORAGE_PARTIAL",
                "空间可能不够，按预算先做 · free=$freeBytes need≈$estimateBytes " +
                    "budgetSegs=$budgetSegs pending=$pending seg=$segBytes")
        }
        var spaceStopped = false
        // R175 · P2-7：budgetSegs 是「这次还能新合成多少段」。原来拿 wavs.size
        // （含跳过复用的旧段）去比，纯续跑一个字节没写也会被判定空间用完、
        // 提前 break 卡在合并之前。只数真正落盘的新段。
        var newlyWritten = 0
        // R183 · 真机日志实证：每段 50~220 秒，用户等 4 分 23 秒只出 1 段就点了
        // 停止。进度里给「按当前速度还需约多久」，让人知道不是卡死，也好决定
        // 要不要整本做。只统计真正合成的新段，跳过的旧段不算进均值。
        var segCostSum = 0L
        var segCostCount = 0
        // R266 · 本次任务里已经回头重做过的段。失败也只试一次，标记留给下次
        // 「继续制作」再认领，不在这里反复重试把主循环拖死。
        val handledRedo = mutableSetOf<Int>()
        // R452 · 用户新点一次「重做」的代数游标与「标记还在但挑不动」节流计数。
        // 开局取当前值，避免把开跑前就存在的历史标记误当成新动作。
        var seenMarkSeq = SegPlan.markSeq
        var stuckRedoCount = 0
        // R300 · 用户口径：不是整本跑完才统一拼，是「这一章的小块做完，这章
        // 立刻自动拼成一个章音频」。同章段在 toSpeak 里是连续区间，先按章归好
        // 索引、记下每章最后一段，主循环走到边界就 mergeChapterAuto（登记 +
        // markDone + 清这一章的小块），然后接着做下一章，段进度与通知一直有
        // 动静。收尾那次 ensureChapterAudios 只当补漏网：正常路径到收尾时各
        // 章都已拼过，hasChapterAudio 会直接跳过，不再是「全部跑完再拼」。
        val chapterSegIndices = LinkedHashMap<Int, MutableList<Int>>()
        segChapter.forEachIndexed { idx, ch ->
            chapterSegIndices.getOrPut(ch) { mutableListOf() }.add(idx)
        }
        val chapterLastIndex = chapterSegIndices.mapValues { (_, idxs) -> idxs.last() }
        val chapterAtBoundary = chapterLastIndex.entries.associate { (ch, last) -> last to ch }
        val mergedThisRun = mutableSetOf<Int>()
        val deferredChapters = mutableSetOf<Int>()
        var chaptersMade = 0
        var chaptersSkipped = 0
        // R346 · 「已固化」＝拼好转码、chapter_done.json 记着它。
        // R361 · 小块删不删看设置开关，不再算「已固化」的判据；判定只认章状态，
        // 这是唯一事实口径：本次即时拼好的章也在册；运行中目录页手动拼章
        // 靠主循环每段刷新 doneChapterFiles 认出来，不会漏。
        fun chapterSealed(ci: Int): Boolean = ci >= 0 &&
            ci !in incompleteChapters &&
            (ci in mergedThisRun ||
                doneChapterFiles[ci]?.let { it.isFile && it.length() > 44 } == true)
        // R346 · 固化后残留的孤儿重做标记只清、绝不重做：小块早删了，
        // 重做只会写出一堆用不上的 WAV，还让目录页格子一直转黄。
        fun clearSealedRedo(ci: Int) {
            SegPlan.clearSegs(work, chapterSegIndices[ci].orEmpty())
        }
        // 该章是否还有「小块重做」没消化：有就先别拼，等插队重做完再拼，
        // 否则旧声音被拼进成品就再也改不回来。
        // R346 · 认标记不认 handledRedo：失败段的标记还在就是没消化（R329），
        // handledRedo 只管别在同一次运行里反复重试把主循环拖死（R266）。
        fun chapterRedoLeft(ci: Int): Boolean =
            !chapterSealed(ci) && SegPlan.pending(work).any { key ->
                val j = key.removePrefix("seg:").toIntOrNull() ?: return@any false
                j in toSpeak.indices &&
                    chapterSegIndices[ci]?.contains(j) == true &&
                    !SegDrops.matches(dropSnap, dropWav(j), dropText(j))
            }
        fun tryMergeChapter(ci: Int, at: Int) {
            if (ci in mergedThisRun || cancelRequested || spaceStopped) return
            // R346 · 已固化章不再进 deferred 每段重试，顺手清掉孤儿标记。
            if (chapterSealed(ci)) {
                clearSealedRedo(ci)
                mergedThisRun.add(ci); deferredChapters.remove(ci); chaptersSkipped++
                return
            }
            if (chapterRedoLeft(ci)) { deferredChapters.add(ci); return }
            val app = appCtx
            // R330 · 用户口径：听着不对的小块要能先重做，再亲手点「拼接并转码」。
            // 拼了之后小块删不删看 R361 开关；旧声音会被固化进成品，
            // 坏块再改只能整章重来。所以关掉「自动拼成整章」后章边界不再抢着拼，小块原样留着；
            // 开关开时行为不变：这一章小块做完立刻拼成这一章音频、接着做下一章。
            if (app == null || !Prefs.autoMergeChapter(app)) {
                deferredChapters.add(ci)
                return
            }
            // R444 · 半成品章的旧登记（chapter_done + 音频库）都不许挡住
            //「补齐缺口段后重新拼成完整章」；拼成功会在下面 remove(ci)，
            // 本轮不会反复重拼。
            val already = ci !in incompleteChapters &&
                (doneChapterFiles[ci]?.let { it.isFile && it.length() > 44 } == true ||
                    (app != null && AudioLibrary.hasChapterAudio(app, book.id, ci)))
            if (already) {
                mergedThisRun.add(ci); deferredChapters.remove(ci); chaptersSkipped++
                return
            }
            if (app == null) return
            val parts = mutableListOf<File>()
            var allOk = true
            for (j in chapterSegIndices[ci].orEmpty()) {
                val wn = dropWav(j)
                if (SegDrops.matches(dropSnap, wn, dropText(j))) continue
                val f = File(work, wn)
                if (!f.isFile || f.length() <= 44L) { allOk = false; break }
                parts.add(f)
            }
            if (!allOk || parts.isEmpty()) {
                deferredChapters.add(ci)
                EventLog.log(EventLog.Kind.PIPELINE, "CHAPTER_MERGE_DEFER",
                    "ch=${ci + 1} · 有段还没好，先留着小块等收尾补")
                return
            }
            // R329 · 清标记必须等拼章真的成功：拼接 / 登记 / 章状态任一步
            // 失败都会保留小块，提前清掉等于把「这段要重做」的证据抹了，
            // 旧声音会被下次补拼固化进成品，再也修不回来。
            val r = AudioOps.mergeChapterAuto(app, book.id, book.title, ci, parts,
                gapMs = config.gapMs, declickMs = Prefs.mergeDeclickMs(c))
            if (r.ok) {
                // 拼好即清标记：这一章已合成，就没有「小块重做」这回事了
                chapterSegIndices[ci].orEmpty().forEach { j -> SegPlan.clearRedo(work, "seg:$j") }
                mergedThisRun.add(ci); deferredChapters.remove(ci); chaptersMade++
                // R444 · 补齐并重拼成功后这章已是完整章，本轮后续段不再按
                // 半成品口径重算，避免主循环每段重读 doneChapterFiles 时再判一遍。
                incompleteChapters.remove(ci)
                emit("正在生成声音", at + 1, annotated.size, gateFails + synthFails,
                    "第 ${ci + 1} 章已拼好，接着做下一章",
                    chapterProgress = _state.value.chapterProgress)
            } else {
                deferredChapters.add(ci)
                EventLog.log(EventLog.Kind.PIPELINE, "CHAPTER_MERGE_DEFER",
                    "ch=${ci + 1} · " + r.reason)
            }
        }
        // R235 · 每段实时读一次 Prefs。音色分套（voiceStamp / cacheKey /
        // VoiceCache.switchTo）仍锁在开跑时那一次，绝不因运行中改设置换套、
        // 不删已做好的段、不把进度归零 —— R220 硬口径不破。
        data class LiveSeg(val text: String, val speaker: String,
                           val params: SynthInput.Params, val knobs: TtsKnobs)
        fun liveSeg(i: Int): LiveSeg {
            val raw = annotated[i]
            val perf = Prefs.defaultPerf(c)
            val voice = Prefs.voiceDescription(c)
            val base = if (Prefs.nonVerbal(c)) NonVerbal.apply(raw) else raw
            val style = perf.styleInstruct()
            val built = VoiceProfile.buildWithReport(voice, style, base.instruct)
            EventLog.log(EventLog.Kind.ENGINE, "PRODUCE_VOICE",
                "seg=${i + 1} · voice=${Prefs.voiceStamp(c).take(8)} · 开跑时=${voiceStamp.take(8)} · " +
                    "instructChars=${built.first.length}")
            return LiveSeg(base.text, base.speaker,
                SynthInput.params(c, built.first, style), Prefs.ttsKnobs(c))
        }
        // 缓存上一份实时参数：重做 / 重试同一段时不重复读盘
        var lastLive: LiveSeg? = null
        // R278 · 1.1.31 真机日志实证：续跑恢复时前 300+ 段逐条打
        // 「段 N 已有音频，跳过」，详细日志被同一句话撑到 1MB（事件 266554 / 详细 1010942 字节），
        // 真正有用的合成与报错全被淹掉。改成按窗口汇总：跳过原因（wav / chapter）、
        // 首尾段号、条数一条不少，日志从 O(N) 降到 O(N/500)。
        // 「已手工删除」是用户行为证据，仍逐条保留，不并入汇总。
        var skipWav = 0
        var skipChapter = 0
        var skipFirst = -1
        var skipLast = -1
        // R437 · 真机反馈「点继续制作，上一章还没做完就跳到下一章转圈」。
        // 代码里 covered（该章已有章音频）会让这一章剩余段全部跳过。
        // 这里按章汇总一份只读诊断：被覆盖跳过的是哪几章、各跳过几段、
        // 那份章音频当初拼了几块 / 计划几块。行为一字不改，日志量仍是 O(章数)。
        val coveredByChapter = mutableMapOf<Int, Int>()
        fun flushSkip() {
            val n = skipWav + skipChapter
            if (n <= 0) return
            EventLog.log(EventLog.Kind.PIPELINE, "TTS_SKIP",
                "跳过 $n 段已有音频 · 段 $skipFirst~$skipLast · wav=$skipWav chapter=$skipChapter",
                level = EventLog.Level.TRACE,
                fields = mapOf("src" to "summary"))
            if (skipChapter > 0) {
                val meta = try { AudioTree.readDoneMeta(work) }
                    catch (_: Throwable) { emptyMap() }
                val detail = coveredByChapter.toSortedMap().entries.joinToString(" ") { (ch, cnt) ->
                    val m = meta[ch]
                    "ch=${ch + 1}:跳$cnt" +
                        (if (m != null) "/拼${m.segments}计划${m.planned}" else "/旧记录无元数据")
                }
                EventLog.log(EventLog.Kind.PIPELINE, "CHAPTER_COVERED_SKIP",
                    "章音频覆盖跳过 $skipChapter 段 · $detail",
                    level = EventLog.Level.TRACE, fields = mapOf("src" to "covered"))
            }
            coveredByChapter.clear()
            skipWav = 0
            skipChapter = 0
            skipFirst = -1
            skipLast = -1
        }

        /**
         * R405 · **远端最高优先级**：在「这一小段完整收尾之后、下一段开始之前」
         * 给远端让路。调用点在 for 循环末尾，此时 wav 已落盘、进度已 emit、
         * 章边界拼接也做完了，绝不掐断正在推理的段。
         *
         * 不做的四件事（用户要求「别把书的节奏搞崩」）：
         *  · 不改 phase / 不写 stopped / 不重建 Progress，_state.running 保持 true；
         *  · 不丢段号、不重算切分、不动 wavs / segStartBytes / chapterProgress；
         *  · 不释放前台服务与唤醒锁（让路期间定期 touch）；
         *  · 不自动排队列、不补拼、不清 redo 标记。
         *
         * @return false = 用户点了停止或让路后模型没加载回来，主循环该收尾退出。
         */
        fun yieldToRemoteIfNeeded(i: Int): Boolean {
            if (ttsHandle == 0L || !SynthArbiter.producerShouldYield()) return true
            setYielding(true)
            // ① 释放 talker：ttsLoadGated 的全局 loadBusy 不空出来，
            //    远端 ClipSynth 永远加载不了模型（会误报「声音模型正在装载」）。
            try { NativeEngine.ttsFreeGated(ttsHandle) } catch (_: Throwable) { }
            ttsHandle = 0L
            SynthArbiter.markProducerYielded()
            // running 不变，只把通知文案说明白：是在让路，不是卡死也不是停了。
            // R417 · 1.1.69 真机 01:41:26.906 done=13 → 01:41:28.024
            // done=14：让路发生在循环顶部、段 14 还没合成，旧写法 emit(i+1)
            // 把进度虚报一格，让路 4 分半里数字不动、恢复后仍报 14。
            // 文案已经说了「段号与进度不变」，这里就别推 done。
            emit("远端优先 · 这一小段已存好", _state.value.done, annotated.size,
                gateFails + synthFails,
                "远端请求优先，这一小段已存好；这批做完接着做，不用重来",
                chapterProgress = _state.value.chapterProgress)
            EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_YIELD",
                "seg=${i + 1}/${annotated.size} · 远端待处理 ${SynthArbiter.remotePending()} 条 · 当前小块已落盘")
            val t0 = android.os.SystemClock.elapsedRealtime()
            var guard = 0
            // ② 等整批远端排空；四条 / 八条连续跑完，中间不抢回引擎。
            //    另有公平上限：真遇上源源不断的远端，也放书跑一段，不饿死。
            while (!cancelRequested) {
                // R406 · 两个出口都要连引擎层一起判：只判 owner 会与远端
                //「已 CAS、未 ttsLoadGated」的毫秒级窗口对撞，让首条吃
                //「声音模型正在装载」被判失败。
                val engineFree = !SynthArbiter.isShortBusy() &&
                    !NativeEngine.isLoadBusy()
                val drained = !SynthArbiter.producerShouldYield() && engineFree
                val fair = android.os.SystemClock.elapsedRealtime() - t0 >=
                    SynthArbiter.MAX_YIELD_WAIT_MS
                if (drained || (fair && engineFree)) break
                try { Thread.sleep(200L) }
                catch (_: InterruptedException) {
                    // R406 · 旧写法直接 return false：不写 halted、不复位仲裁器，
                    // 书会顶着 producerYielded=true 跑完收尾并报「完成」。
                    Thread.currentThread().interrupt()
                    _state.value = halted(i, annotated.size, gateFails + synthFails)
                    SynthArbiter.markProducerResumed()
                    EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_YIELD_INTERRUPTED",
                        "seg=${i + 1} · 让路等待被中断 · 已做段全留着",
                        level = EventLog.Level.WARN)
                    setYielding(false)
                    return false
                }
                // 唤醒锁 30 分钟不 touch 会被系统放掉，让路期间照喂。
                if (++guard % 25 == 0) {
                    try {
                        ProduceService.touch(c, "让路给远端请求")
                    } catch (_: Throwable) { }
                }
                if (SynthArbiter.shouldLogYield(android.os.SystemClock.elapsedRealtime())) {
                    EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_YIELD_WAIT",
                        "seg=${i + 1} · 远端还剩 ${SynthArbiter.remotePending()} 条 · 书在段边界等着")
                }
            }
            if (cancelRequested) {
                // 用户点停止：不重新加载，按正常收尾退出，已做段全留着。
                // R406 · 双保险：清掉可能由别处带进来的进程级取消标志，
                // 并复位让路态，别把后续远端请求挡在门外。
                try { NativeEngine.nativeCancelReset() } catch (_: Throwable) { }
                SynthArbiter.markProducerResumed()
                _state.value = halted(i, annotated.size, gateFails + synthFails)
                setYielding(false)
            return false
            }
            // ③ 重新加载 talker + prepare。重试几次，避开远端刚 release 的微小竞态。
            var h = 0L
            for (retry in 0 until 3) {
                h = try {
                    NativeEngine.ttsLoadGated(tk!!.absolutePath, tok!!.absolutePath, null)
                } catch (_: Throwable) { 0L }
                if (h != 0L) break
                try { Thread.sleep(200L) } catch (_: InterruptedException) { break }
            }
            if (h == 0L) {
                EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_RESUME_FAIL",
                    "seg=${i + 1} · 让路后模型没加载回来，已做段全留着，点「接着做」就行",
                    level = EventLog.Level.WARN)
                _state.value = halted(i, annotated.size, gateFails + synthFails)
                setYielding(false)
            return false
            }
            try {
                SynthInput.prepare(c, h)
            } catch (e: Throwable) {
                try { NativeEngine.ttsFreeGated(h) } catch (_: Throwable) { }
                EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_RESUME_FAIL",
                    "seg=${i + 1} · 模式输入没准备好，已做段全留着",
                    level = EventLog.Level.WARN)
                _state.value = halted(i, annotated.size, gateFails + synthFails)
                setYielding(false)
            return false
            }
            ttsHandle = h
            SynthArbiter.markProducerResumed()
            EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_RESUME",
                "seg=${i + 1} · 整批远端已排空 · 从下一段接着做，段号与进度不变")
            emit("正在生成声音", _state.value.done, annotated.size, gateFails + synthFails,
                "已生成 ${_state.value.done}/${annotated.size} 段声音 · 远端做完接着来",
                chapterProgress = _state.value.chapterProgress)
            setYielding(false)
            return true
        }
        try {
            for ((i, a) in toSpeak.withIndex()) {
                // R346 · 运行中目录页手动「拼接并转码」会写 chapter_done.json，
                // 这里逐段刷新，已固化的章当场认出来；读失败保留旧快照，
                // 绝不因读盘失败把 covered 抹掉、误触发整章重做。
                doneChapterFiles = loadDoneChapters(doneChapterFiles)
                val live = liveSeg(i)
                if (newlyWritten >= budgetSegs) { spaceStopped = true; break }
                if (cancelRequested) {
                    _state.value = halted(i, annotated.size, gateFails + synthFails)
                    return
                }
                // R405 · 「上一段已落盘、下一段还没开始」就是段边界：远端来了
                // 在这里让路，不掐断正在推理的段；放循环顶部也让 continue 分支
                // 的下一次迭代照样检查到。书的第一段开始前同样会让，不必先等
                // 它跑完一分钟才响应远端。
                if (!yieldToRemoteIfNeeded(i)) return
                val segStart = wavs.size
                val wavName = dropWav(i)
                val wav = File(work, wavName)
                // R233 · 手工删掉的段：不合成、不复用、也不进整本/整章拼接。
                // 进度仍往前走，避免「做了半天数字不动」的错觉。
                if (SegDrops.matches(dropSnap, wavName, dropText(i))) {
                    EventLog.log(EventLog.Kind.PIPELINE, "TTS_SKIP",
                        "段 ${i + 1}/${toSpeak.size} 已手工删除，不参与合成与拼接",
                        level = EventLog.Level.TRACE,
                        fields = mapOf("seg" to (i + 1).toString(), "src" to "dropped"))
                    // R368 · 手工删掉的段也要往前走，但别把开局设好的累计进度
                    // 倒退回 i+1（续跑时前 N 段正是这类段）。
                    emit("正在生成声音", maxOf(_state.value.done, i + 1),
                        annotated.size, gateFails + synthFails,
                        "已生成 ${i + 1}/${annotated.size} 段声音",
                        chapterProgress = _state.value.chapterProgress)
                    // R297 · 标记后又被手工删掉的段不再合成，标记也不能永久留着：
                    // 否则目录页格子一直转黄、每秒读盘还一直带着它。
                    SegPlan.clearRedo(work, "seg:$i")
                    // R300 · 章末最后一段正好被删掉时也不能漏了拼这一章
                    chapterAtBoundary[i]?.let { tryMergeChapter(it, i) }
                    deferredChapters.toList().forEach { tryMergeChapter(it, i) }
                    continue
                }
                val ci = segChapter.getOrElse(i) { -1 }
                val sealedCi = chapterSealed(ci)
                val doneWav = if (ci >= 0) doneChapterFiles[ci] else null
                // R444 · 半成品章音频不再整章覆盖跳过：缺的段没有散 wav 时
                // covered 为 false，会真的重新合成；已有散 wav 的段仍走 already。
                val covered = doneWav != null && doneWav.isFile && doneWav.length() > 44 &&
                    ci !in incompleteChapters &&
                    !(wav.exists() && wav.length() > 44)
                val already = wav.exists() && wav.length() > 44
                // R235 · 运行中也可能刚标记重做，逐段重读 redo.json
                // R346 · 已固化章的孤儿标记不触发重新合成；下方 skip 分支会清掉它。
                val redoSeg = !sealedCi && "seg:$i" in SegPlan.pending(work)
                val skip = (covered || already) && !redoSeg
                // R157 · 第二份真机日志：每次「继续制作」都从 TTS_INPUT 段 1/88 打起，
                // 看起来像从头重算，实际前 9 段走的是下面这个「已有音频」跳过分支。
                // 把日志和前台通知挪到真正要合成的段上；跳过段只记一条精简 SKIP。
                // 用户之前报过「愣住、不知道后面进哪张」，这条日志误导也占一份。
                if (skip) {
                    // R278 · 不再逐段写盘；攒够一批或收尾时打一条汇总
                    if (covered) {
                        skipChapter++
                        val cci = segChapter.getOrElse(i) { -1 }
                        if (cci >= 0) coveredByChapter[cci] = (coveredByChapter[cci] ?: 0) + 1
                    } else skipWav++
                    if (skipFirst < 0) skipFirst = i + 1
                    skipLast = i + 1
                    if (skipWav + skipChapter >= 500) flushSkip()
                } else {
                    // R449 · 主循环因 redo 标记重做的段，唤醒锁与日志统一写「重做段」，
                    // 不再冒充「合成段 N」；登记进 handledRedo，本段收尾时
                    // 插队重做不会再挑中同一段做第二次（R266 口径）。
                    if (redoSeg) handledRedo.add(i)
                    // R454 · 只在界面锚点上写真动手的段号：不走 emit，
                    // 不动 done / stage / 通知，也不多发一帧进度噪声。
                    // 下游顶部标题、制作章、格子转圈全读这一份真值。
                    markBusy(i)
                    // R459 · 重做一段要 2~9 分钟（12-23 日志：段 12 从 07:30:28
                    // 跑到 07:39:32）。旧链路只在**做完之后**才 emit，文案还写着
                    // 「正在重做段 N」（时态反了）；推理期间通知钉在开局那条
                    // 「已续上 12/1960 段，从第 13 段接着做」，done 也不涨，
                    // 用户对着琥珀圈干等。动手前先切阶段：stageChanged 让通知
                    // 立即更新、不靠 1.5s 节流；done 沿用已有真值，绝不倒退。
                    if (redoSeg) emit("正在重做小块", _state.value.done, annotated.size,
                        gateFails + synthFails,
                        "正在重做段 ${i + 1} · 做完继续往前做", busySeg = i)
                    ProduceService.touch(c.applicationContext,
                        if (redoSeg) "重做段 ${i + 1}/${toSpeak.size}"
                        else "合成段 ${i + 1}/${toSpeak.size}")
                    val v = live.params
                    lastLive = live
                    // R257 · 1.1.30 真机日志实证：这里原来把正文前 50 字与
                    // instruct（音色描述/导演指令）原文写进日志，R225 的「零落盘」
                    // 漏了这一处。全部改长度 + 短哈希，排查仍够用（段号、字数、
                    // 指令长度、音色是否变化），但不再落用户内容。
                    EventLog.log(EventLog.Kind.ENGINE, "TTS_INPUT",
                        "段 ${i + 1}/${toSpeak.size} · " +
                            "text=${EventLog.safe(live.text)} · " +
                            "instruct=${EventLog.safe(v.instruct)} · " +
                            "speaker=${EventLog.safe(live.speaker)}",
                        level = EventLog.Level.TRACE,
                        fields = mapOf("seg" to (i + 1).toString(),
                            "textChars" to live.text.length.toString(),
                            "instructChars" to (v.instruct?.length ?: 0).toString(),
                            "lang" to "chinese", "mode" to ModelStore.currentMode(c).id,
                            "speakerParam" to EventLog.safe(v.speaker),
                            "src" to if (redoSeg) "redo" else "new"))
                    // R235 · 参数只给真正合成的那一段用；运行中改设置下一段即生效
                    lastParams = v
                }
                if (skip) {
                    if (covered) {
                        if (usedDoneChapters.add(ci)) {
                            wavs.add(doneWav!!)
                            segStartBytes.add(cursorBytes)
                            cursorBytes += (doneWav.length() - 44) + gapBytes
                        } else {
                            segStartBytes.add(cursorBytes)
                        }
                    } else {
                        wavs.add(wav)
                        segStartBytes.add(cursorBytes)
                        cursorBytes += (wav.length() - 44) + gapBytes
                    }
                    SegPlan.clearRedo(work, "seg:$i")
                } else {
                    val segT0 = System.currentTimeMillis()
                    var ok = false
                    var lastCode = -1
                    for (attempt in 0..1) {
                        if (cancelRequested) {
                            _state.value = halted(i, annotated.size, gateFails + synthFails)
                            return
                        }
                        val v = lastParams ?: live.params
                        val cur = lastLive ?: live
                        val code = try {
                            NativeEngine.ttsSynthesize(ttsHandle, cur.text, v.instruct, v.speaker, "chinese",
                                wav.absolutePath, cur.knobs)
                        } catch (t: Throwable) {
                            EventLog.log(EventLog.Kind.ENGINE, "TTS_ERROR", t.message ?: "")
                            -99
                        }
                        lastCode = code
                        if (code == 0 && wav.exists() && wav.length() > 44) { ok = true; break }
                        wav.delete()
                    }
                    if (!ok) {
                        synthFails++
                        // R432 · 旧写法把 done 写成循环下标 i、逐章表整个丢掉：
                        // 续跑时前 N 段已落盘，i 从 0 起，段一失败进度就归零；
                        // 下次继续又从空逐章表开局。一律走 halted() 同源真值。
                        val stoppedHere = halted(i, annotated.size, gateFails + synthFails)
                        _state.value = stoppedHere.copy(
                            stage = "没完成",
                            message = "第 ${i + 1} 段没生成声音（${SynthErrors.reason(lastCode, false)}）；" +
                                "前面 ${stoppedHere.done} 段都留着，" +
                                "点「接着做」从这一段接着做，不会重算切分")
                        EventLog.log(EventLog.Kind.PIPELINE, "TTS_SEG_ABORT",
                            "seg=${i + 1} code=$lastCode kept=${stoppedHere.done}")
                        return
                    }
                    if (cancelRequested) {
                        // 停止发生在这段推理途中：这段结果不要了，直接收尾
                        try { wav.delete() } catch (_: Throwable) { }
                        _state.value = halted(wavs.size, annotated.size, gateFails + synthFails)
                        return
                    }
                    wavs.add(wav)
                    newlyWritten++
                    segCostSum += (System.currentTimeMillis() - segT0).coerceAtLeast(0L)
                    segCostCount++
                    SegPlan.clearRedo(work, "seg:$i")
                    // R459 · 主循环体内这条路径以前只有插队路径记 SEG_REDO_DONE：
                    // 12-23 07:30 重做段 12 跑了 9 分钟，日志里没有任何「重做完成」
                    // 节点，前端只能靠 2s 心跳读到标记清掉、琥珀圈变绿。补一个
                    // 同源收尾点，下一份诊断能直接对上「动手段 / 完成段 / 下一锚点」。
                    if (redoSeg) EventLog.log(EventLog.Kind.PIPELINE, "SEG_REDO_DONE",
                        "seg=${i + 1} · ${wav.length()} 字节 · src=main")
                    segStartBytes.add(cursorBytes)
                    cursorBytes += (wav.length() - 44) + gapBytes
                }
                // R417 · 1.1.69 真机 13:55:44.086 bottom=87 → 13:57:11.238
                // bottom=1 并一直钉在 1：开局帧用 restoredChapter（全表、
                // 固化章 1f），循环里却用稀疏的 perChapterDone.mapValues，
                // 固化章干脆不在表里，emit 取「最靠前未完成章」就选到章号
                // 很小、比例很低的早章。两处必须同一口径，下球才跟得住。
                // R445 · 续跑「节错位」真因：skip 分支也会 wavs.add(已有 wav /
                // 章成品)，让 wavs.size > segStart 成立；旧代码对每一段都 +1，
                // 而开局扫盘的 doneByChapter 已把这批段算过一遍 —— 二次计数把
                // 逐章比例从 33/76 一路顶到 100%，makingChapter 提前跳到下一章，
                // 顶部写「正在制作第 4 章」、第 3 章其实只做了 59/76 段。
                // 只有本段真新合成、且开局没算过的段才推进逐章完成数。
                val chapterSnapshot = if (!skip && wavs.size > segStart) {
                    val ci = segChapter.getOrElse(i) { -1 }
                    if (ci >= 0 && ci !in sealedChapters && !countedAtStart[i])
                        perChapterDone[ci] = (perChapterDone[ci] ?: 0) + 1
                    perChapterTotal.mapValues { (ch, total) ->
                        if (ch in sealedChapters) 1f
                        else ((perChapterDone[ch] ?: 0).toFloat() /
                            total.coerceAtLeast(1).toFloat()).coerceIn(0f, 1f)
                    }
                } else _state.value.chapterProgress
                val left = annotated.size - (i + 1)
                val avg = if (segCostCount > 0) segCostSum / segCostCount else 0L
                val eta = if (avg > 0L && left > 0) avg * left else 0L
                // R368 · 已有音频的跳过段不再逐段 emit：开局那一条已经把累计
                // 进度设到真实值，这里再按 i+1 发只会把进度倒退回 1、并把
                // OVERLAY_PCT 刷成 O(N) 条。只有真正合成/重做过的段才推进。
                if (!skip) emit("正在生成声音", i + 1, annotated.size,
                    gateFails + synthFails,
                    (if (redoSeg) "已重做段 ${i + 1} · 继续往前做"
                     else "已生成 ${i + 1}/${annotated.size} 段声音") +
                        if (eta > 0L) " · 按当前速度还需约 ${formatEta(eta)}" else "",
                    chapterProgress = chapterSnapshot)
                // R266 · 段级重做就地接上：不排「整章新任务」进队列（那样得等整本
                // 跑完才轮到，任务一停队列还会永久暂停），也不追加到 wavs，
                // 直接覆盖同一个文件，拼接读到的就是新声音。
                // R297 · 旧做法把整批 backlog 在一段收尾后一次性同步跑完：
                // N 段 × 几分钟全堵在这里，进度钉住、通知不刷、唤醒锁 30 分钟
                // 不 touch 被释放，真机上就是「点了重做就卡死、不往前推进」。
                // 现在每段收尾只插队做标记里最早的那一个，做完立刻 emit 一次
                // 回主循环，done 继续涨、通知与浮窗继续动。
                // R346 · 先清「已固化章」的孤儿重做标记：手动拼章、并发写回都可能
                // 留下 seg: 标记，而这一章的小块早删了；留着它后面每段收尾都会
                // 回头重做旧章、进度钉住不往前走。只认 chapter_done.json，
                // 还在制作中的章一个不碰。按标记数清理，不扫全章表。
                val redoNow = SegPlan.pending(work)
                for (key in redoNow) {
                    val j = key.removePrefix("seg:").toIntOrNull() ?: continue
                    if (j !in toSpeak.indices) continue
                    if (chapterSealed(segChapter.getOrElse(j) { -1 }))
                        SegPlan.clearRedo(work, key)
                    // R452 · 本轮已拼好的章里残留的标记同样是孤儿：小块已固化，
                    // 留着只会让 chapterRedoLeft 永远为真、这一章永远 defer。
                    else if (segChapter.getOrElse(j) { -1 } in mergedThisRun)
                        SegPlan.clearRedo(work, key)
                }
                // R452 · 1.1.86 真机日志实证（12-20 01:05:12）：用户对「本次运行
                // 已重做过、主循环已越过」的段再点一次重做，标记写进 redo.json
                // 后 1 小时 42 分没被消费，主循环 99→136 一路往前冲，151 章
                // 「还有 1 段待重做，先重做完再拼」永远等不到拼章/转码。
                // 根因：handledRedo 是「本次运行别反复重试同一段」的抑制集
                // （R266/R346），按段号永久记住；nextRedo 的 j !in handledRedo
                // 把用户新写的标记也一并排除，chapterRedoLeft 又「认标记不认
                // handledRedo」，于是章永久 defer。这里只把「用户刚标记的段」
                // 移出抑制集；失败段重做失败后仍被抑制，R266 口径一字不动。
                val markSeq = SegPlan.markSeq
                if (markSeq != seenMarkSeq) {
                    seenMarkSeq = markSeq
                    val revived = SegPlan.lastMarked.count { handledRedo.remove(it) }
                    if (revived > 0)
                        EventLog.log(EventLog.Kind.PIPELINE, "SEG_REDO_REVIVED",
                            "n=$revived · 用户重新标记，本轮允许再重做一次 " +
                                "(失败段仍按 R266 抑制)")
                }
                // R459 · 12-20 与 12-23 两份真机日志的同一类投诉：「点了重做，
                // 它没去重做那个音频小块，还是往前冲」。旧 nextRedo 只认 j <= i
                //（已经越过、能回头认领的段）；标记段在主循环前方时只能等主循环
                // 逐段走过去，中间每段 2~3 分钟，几十格就是一小时以上。R452 修的是
                // 「标记被 handledRedo 永久抑制」，没修这个。改成段边界统一调度：
                // 当前段一做完，就把**同章内最早的标记段**插队重做，无论前后。
                // 同章限定不许动：插队会把 busySeg / 制作章 / 转圈格带到别的章。
                val curChapter = segChapter.getOrElse(i) { -1 }
                // R460 · 12-23 用户真机实证（多选重做）：勾了好几个小块点重做，
                // 后台是「往前推一格 → 回去重做一格 → 再往前推一格 → 再回去重做
                // 一格」。R459 虽然让段边界能立刻插队，但每段收尾只挑 minOrNull()
                // 一个标记段，做完就把控制权还给主循环；下一段收尾再挑下一个，
                // 于是主循环新段与重做段严格交替。N 个标记就要穿插 N 个新段，
                // 每段 2~3 分钟，用户盯着看就是「重做不痛快、一直在往前冲」。
                // 要的是：这批标记按段号顺序**连续做完**，再回主循环往前推。
                // R297 当年禁的是「一段收尾里整批同步跑完、进度钉住、通知不刷、
                // 唤醒锁 30 分钟不 touch」；R459 之后每段都有独立的阶段帧、
                // 锚点、touch 与完成节点，所以连续跑不会再变成卡死。这里仍然
                // 一段一段做、一段一帧，只是不在中间把控制权交还主循环。
                var redoBatchDone = 0
                var redoBatchLast = -1
                var redoBatchPicked = false
                var redoBatchStopped = false
                while (!cancelRequested) {
                    val nextRedo = SegPlan.pending(work)
                        .filter { it.startsWith("seg:") }
                        .mapNotNull { it.removePrefix("seg:").toIntOrNull() }
                        .filter { j -> j in toSpeak.indices && j !in handledRedo &&
                            segChapter.getOrElse(j) { -1 } == curChapter &&
                            segChapter.getOrElse(j) { -1 } !in mergedThisRun &&
                            // R346 · 已固化章不许再被回头认领
                            !chapterSealed(segChapter.getOrElse(j) { -1 }) &&
                            !SegDrops.matches(dropSnap, dropWav(j), dropText(j)) }
                        .minOrNull()
                    if (nextRedo == null) break
                    redoBatchPicked = true
                    handledRedo.add(nextRedo)
                    // R459 · 后台在重做这一段，界面锚点必须跟着它走：旧写法只换
                    // stage、不传 busySeg，顶部 / 制作章 / 转圈格还停在刚做完的
                    // 主循环段，后台与前端展示脱节。批内每段都移一次锚点，
                    // 界面转圈就跟着重做顺序一格一格走。
                    markBusy(nextRedo)
                    // R460 · 批内剩下几个要重做，说在通知里，用户不必对着琥珀格猜。
                    val redoLeft = SegPlan.pending(work).size
                    emit("正在重做小块", i + 1, annotated.size, gateFails + synthFails,
                        "正在重做段 ${nextRedo + 1} · 还剩 $redoLeft 个待重做",
                        chapterProgress = chapterSnapshot, busySeg = nextRedo)
                    // 重做同样要喂唤醒锁，否则连续重做超过 UNIT_TIMEOUT_MS
                    // 锁被系统释放，推理会挂在半路。批内每段都喂一次。
                    ProduceService.touch(c.applicationContext, "重做段 ${nextRedo + 1}")
                    val wj = File(work, dropWav(nextRedo))
                    val lj = liveSeg(nextRedo)
                    val code = try {
                        NativeEngine.ttsSynthesize(ttsHandle, lj.text,
                            lj.params.instruct, lj.params.speaker, "chinese",
                            wj.absolutePath, lj.knobs)
                    } catch (t: Throwable) { -99 }
                    if (code == 0 && wj.exists() && wj.length() > 44) {
                        SegPlan.clearRedo(work, "seg:$nextRedo")
                        EventLog.log(EventLog.Kind.PIPELINE, "SEG_REDO_DONE",
                            "seg=${nextRedo + 1} · ${wj.length()} 字节")
                        redoBatchDone++
                        redoBatchLast = nextRedo
                    } else {
                        // R266 / R346 · 本次运行不再反复重试这个失败段：旧写法
                        // handledRedo.remove 会让下一段收尾又挑中它，每段都重做
                        // 一次，进度钉在旧章不往前走。标记仍留在 redo.json，
                        // chapterRedoLeft 认标记不认 handledRedo，章边界照样
                        // 不许拼这一章（R329 口径不破），留待下次「继续制作」认领。
                        // 失败保留旧 wav 与标记，不删能听的那一份
                        // R449 · code=-5 是上游 QT_STATUS_CANCELLED：用户点停止时
                        // 正在推理的重做段被取消，属于正常收尾，不是「重做坏了」。
                        // 1.1.84 真机日志 03:30:17 把它写成 SEG_REDO_FAIL，
                        // 下一份日志要能一眼区分「被停止打断」与真失败。
                        val cancelled = code == -5
                        EventLog.log(EventLog.Kind.PIPELINE,
                            if (cancelled) "SEG_REDO_CANCELLED" else "SEG_REDO_FAIL",
                            "seg=${nextRedo + 1} code=$code " +
                                (if (cancelled) "被停止打断，标记留着下次继续"
                                 else "留待下次续跑"))
                        // R460 · 失败即收批：标记还在、本轮抑制集也记着它，
                        // 继续挑只会空转；把控制权还给主循环，与 R266 同口径。
                        redoBatchStopped = true
                        break
                    }
                }
                // 批做完（或被失败打断）才切回主阶段一次，不再批内每段抖一次。
                // stage 变化会驱动目录页重读 redo.json，格子由琥珀变回绿色。
                // R459 · 锚点还给主循环当前段，界面跟着「继续往前做」一起回位。
                if (redoBatchDone > 0 || redoBatchStopped) {
                    // 第一段就失败时 redoBatchLast 还是 -1，别写出「末段 0」这种话。
                    val batchNote = if (redoBatchDone > 0)
                        "已重做 $redoBatchDone 段（末段 ${redoBatchLast + 1}） · 继续往前做"
                    else "重做被打断 · 继续往前做"
                    markBusy(i)
                    emit("正在生成声音", i + 1, annotated.size, gateFails + synthFails,
                        batchNote, chapterProgress = chapterSnapshot, busySeg = i)
                }
                // R452 · 标记还在却挑不动时留一条可查的真值，别再出现
                // 「界面说还有 1 段待重做、日志里什么都没有」的黑洞。
                // 按 R400 口径首行 + 每 12 次汇总，不每段刷屏。
                // R459 · 12-23 07:30:28.255 真机日志实证：标记 seg:11 在主循环
                // 前方（当时 i=0），21ms 后主循环正常认领重做，却先打了一条
                // SEG_REDO_STUCK WARN。旧判据只看 nextRedo==null && pending 非空，
                // 分不清「标记在前方马上会被认领」与「标记被抑制集挡住真的挑不动」。
                // STUCK 只对后者留真值，并把被抑制的段号写出来，不再误导诊断。
                val pendingAfter = SegPlan.pending(work)
                val suppressed = pendingAfter
                    .filter { it.startsWith("seg:") }
                    .mapNotNull { it.removePrefix("seg:").toIntOrNull() }
                    .filter { j -> j in toSpeak.indices && j in handledRedo &&
                        segChapter.getOrElse(j) { -1 } == curChapter }
                    .sorted()
                // R460 · nextRedo 现在是批内局部变量，段边界改用「本批一个都没挑动」
                // 判定；被 handledRedo 抑制的同章待办仍照 R459 口径报出来。
                if (!redoBatchPicked && suppressed.isNotEmpty() && !cancelRequested) {
                    stuckRedoCount++
                    if (stuckRedoCount == 1 || stuckRedoCount % 12 == 0)
                        EventLog.log(EventLog.Kind.PIPELINE, "SEG_REDO_STUCK",
                            "at=${i + 1} n=$stuckRedoCount 本轮已抑制=" +
                                suppressed.joinToString(","),
                            level = EventLog.Level.WARN)
                } else stuckRedoCount = 0
                // R300 · 本段收尾后看章边界：这一章小块齐了就立刻拼成章音频、
                // 清掉小块，主循环接着做下一章，不等整本跑完。
                chapterAtBoundary[i]?.let { tryMergeChapter(it, i) }
                deferredChapters.toList().forEach { tryMergeChapter(it, i) }
            }
            if (spaceStopped) {
                // R368 · 与 halted 同一真值口径：wavs 是拼接用的文件列表，
                // 章音频覆盖的段只占一个文件，不能拿来当已完成段数。
                // R407 · 审查 A 的 P1：原来写「没完成」，目录页 three 处派生量分家——
                // 主按钮说「继续制作」、收尾条说「N 段就绪可拼」、网格头说「已暂停」，
                // 点下去第一段就再撞空间预算退出，用户以为「继续」坏了。改成可辨识态。
                _state.value = Progress(false, "空间用完", _state.value.done, annotated.size,
                    gateFails + synthFails,
                    "空间用完了，已做好 ${_state.value.done} 段并都留着；清出空间后再点「接着做」",
                    chapterProgress = _state.value.chapterProgress)
                EventLog.log(EventLog.Kind.PIPELINE, "STORAGE_PARTIAL_STOP",
                    "kept=${wavs.size} newly=$newlyWritten total=${annotated.size} free=$freeBytes")
                return
            }
        } finally {
            // R278 · 尾巴不足一批的跳过段也别丢：return / break / 异常各出口都走这里
            try { flushSkip() } catch (_: Throwable) { }
            // R405 · 让路期间 ttsHandle 可能是 0（已释放给远端），别 free 空句柄。
            if (ttsHandle != 0L) {
                try { NativeEngine.ttsFreeGated(ttsHandle) } catch (_: Throwable) { }
            }
        }
        if (cancelRequested) {
            _state.value = halted(wavs.size, annotated.size, gateFails + synthFails)
            return
        }

        emit("正在按章整理", annotated.size, annotated.size, gateFails + synthFails,
            "正在把各章的小块拼成章音频…",
            chapterProgress = _state.value.chapterProgress)
        // R272 · 用户口径：一本书拼成一份整本.wav 会把手机撑爆，不要整本大文件。
        // 唯一成品形态是「一章一个音频」：主循环已在每章边界 mergeChapterAuto
        // 逐章拼好（R300），这里只补漏——边界没拼成的章才进 byCh。
        // R330 · 不再用 force=true 绕过开关：关掉「自动拼成整章」是用户主动要
        // 留着小块先重做，收尾若偷偷拼掉，手动「拼接并转码」就没意义了。
        // 旧版已落在磁盘的整本.wav 不主动删、list() 仍兼容读取，只是不再新生成。
        val c = appCtx
        val byCh = LinkedHashMap<Int, MutableList<File>>()
        for (i in 0 until toSpeak.size) {
            val wavName = dropWav(i)
            // R233 · 用户删掉的段本来就不该拼进来，也不算「缺块」
            if (SegDrops.matches(dropSnap, wavName, dropText(i))) continue
            val ci = segChapter.getOrElse(i) { -1 }
            if (ci < 0) continue
            // R300 · 这章已在边界拼好并清了小块，收尾不再重复扫它
            if (ci in mergedThisRun) continue
            // R346 · 运行中目录页手动固化的章同样不进补拼清单
            if (chapterSealed(ci)) continue
            // R329 · 还有小块重做没消化的章不补拼：留着标记与小块，
            // 下次续跑重做完再拼，不让旧声音被固化进成品。
            if (chapterRedoLeft(ci)) continue
            byCh.getOrPut(ci) { mutableListOf() }
                .add(File(work, wavName))
        }
        val merged = if (c != null) AudioOps.ensureChapterAudios(c, book.id, book.title, byCh,
            gapMs = config.gapMs, declickMs = Prefs.mergeDeclickMs(c), force = false)
        else 0 to 0
        // R300 · 章边界即时拼的 + 收尾补漏的，才是本次真正做出的章音频数
        val totalMade = chaptersMade + merged.first
        val regWarn = AudioLibrary.writeError
        val outDir = if (c != null)
            AudioLibrary.bookDir(c, book.id, book.title).absolutePath else null
        _state.value = Progress(false, "完成", annotated.size, annotated.size,
            gateFails + synthFails,
            if (regWarn != null) "音频已生成，但记录没写上：$regWarn；文件仍在「我的音频」里"
            else if (totalMade > 0) "做好了，${totalMade} 个章节音频在「我的音频」里"
            else "做好了，可以去「我的音频」听", outDir)
        val t = current
        if (c != null && t != null) {
            val done = t.copy(phase = "done", stage = "完成",
                total = annotated.size, done = annotated.size,
                updatedAt = System.currentTimeMillis(), output = outDir)
            current = done
            TaskResume.save(c, done)
            _resume.value = done
        }
        EventLog.log(EventLog.Kind.PIPELINE, "PRODUCE_DONE",
            "chapters=$totalMade immediate=$chaptersMade late=${merged.first} " +
                "skipped=${merged.second} segs=${annotated.size}")
    }
}
