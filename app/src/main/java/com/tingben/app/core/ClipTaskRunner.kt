package com.tingben.app.core

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.util.Locale

/**
 * R419 · 首页片段与悬浮朗读球共用的合成执行体。
 *
 * 抽出来的理由：不复制一份「让路判定 + 串行 + ClipSynth + 收尾」，否则
 * R401 让路、R403 取消标志复位、计数收尾迟早分叉。
 * 切分沿用 TextSplitter.split() 的句末标点 / 软切 / 硬切口径，**一个数字都不改**。
 * 逐块直出 wav，不转码、不生成 m4a、不拼 merged 作为播放前置。
 *
 * 仲裁：每块进引擎前 awaitAndAcquire(OWNER_CLIP)，与首页片段 / 试听同源；
 * 远端整批优先时排队等待，不抢锁、不判失败、不删任何请求（R405 语义不动）。
 */
object ClipTaskRunner {

    data class Parts(val files: List<File>, val failed: Int)

    suspend fun run(
        c: Context,
        text: String,
        id: String,
        cancelled: () -> Boolean = { false },
        onProgress: suspend (Int, Int) -> Unit = { _, _ -> }
    ): Result<Parts> = withContext(Dispatchers.IO) {
        val chunks = TextSplitter.split(text).first.filter { it.isNotBlank() }
        if (chunks.isEmpty())
            return@withContext Result.failure(IllegalStateException("没有可合成的文字"))
        val dir = ClipLibrary.dir(c)
        val out = mutableListOf<File>()
        var failed = 0
        for ((i, chunk) in chunks.withIndex()) {
            if (cancelled()) return@withContext Result.failure(IllegalStateException("已取消"))
            // R401 · 整本制作 / 远端一句时让路；拿到锁才进 NativeEngine。
            if (!SynthArbiter.awaitAndAcquire(SynthArbiter.OWNER_CLIP)) {
                failed++
                onProgress(i + 1, chunks.size)
                continue
            }
            val f = File(dir, java.lang.String.format(Locale.US, "%s_part%03d.wav", id, i))
            try {
                val r = runCatching {
                    ClipSynth.synthesize(c, chunk, "clip_ball.wav", "悬浮朗读球", outFile = f)
                }
                if (r.isSuccess && f.isFile && f.length() > 44) out += f
                else {
                    failed++
                    try { f.delete() } catch (_: Throwable) { }
                }
            } finally {
                SynthArbiter.release(SynthArbiter.OWNER_CLIP)
            }
            onProgress(i + 1, chunks.size)
        }
        if (out.isEmpty()) Result.failure(IllegalStateException("一块也没合成出来"))
        else Result.success(Parts(out, failed))
    }
}
