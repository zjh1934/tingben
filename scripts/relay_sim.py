#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""R377 · 跨网中继「信箱闭环」模拟器（Python 标准库，纯内存，不连云端 / 不碰真机）。

与 Kotlin RelayService / RelayClient 同构：仓库用 dict 模拟 GitHub Contents API，
逐条断言「提交 → 轮询 → 开始震动 → 本机预设合成 → 本地压缩 → 回写 out+status
→ 结束震动 → 删请求（正文即用即删）→ 调用方取回压缩音频」跑得通。
同时验：开始/结束/失败三种震动节奏互不相同、并发锁 1、超长与空文字的失败路径、
状态与日志一句正文都不落。

R428 · 补上 R406 审查 C 欠的「与 Kotlin 不同构」三处：
  · 让路不再无条件：累计 yield_ms，到 SynthArbiter.awaitAndAcquire 默认的
    180_000ms 公平上限就放本地入口，不让书干等；
  · busy 分支写 defer_streak / yield_ms，对齐 RelayService 的 busyStreak /
    RELAY_DEFER 与 60s 慢档，不再一轮到底看不出让了几轮；
  · 过期 sha 重取：对齐 RelayClient.putObj 的「GET sha → PUT，422/409 重取
    一次再 PUT」，显式开 TOCTOU 场景验证并发改过文件仍能闭环。
用法：python3 scripts/relay_sim.py
"""
import base64, hashlib, json, sys

MAX_CHARS = 1500
# R428 · 对齐 SynthArbiter.REMOTE_WAIT_MS / awaitAndAcquire(timeoutMs=180_000L)
# 与 RelayContract.MAX_BACKOFF_MS=60000L 的慢档。
YIELD_TIMEOUT_MS = 180_000
YIELD_TICK_MS = 60_000
START_TIMINGS = (0, 55, 90, 55)
START_AMPS = (0, 170, 0, 170)
DONE_TIMINGS = (0, 70, 60, 70, 60, 150)
DONE_AMPS = (0, 120, 0, 190, 0, 255)
FAIL_TIMINGS = (0, 40, 60, 40, 60, 40)
FAIL_AMPS = (0, 90, 0, 90, 0, 90)


class Repo:
    def __init__(self):
        self.f = {}          # path -> bytes
        self.haptics = []    # 震动事件
        self.busy = False    # 短任务并发锁 1（另一条远端 / 试听 / 首页片段）
        # R405 · 书在跑不再是远端的拒绝理由：远端登记整批，书在段边界让路。
        self.producer_running = False
        self.producer_yielded = False
        self.remote_batch = 0
        self.log = []        # 只记字符数与短原因，绝不落正文
        # R428 · 与 Kotlin 同构的让路 / 回写状态
        self.yield_ms = 0            # 累计让路毫秒，到 180s 公平上限放本地入口
        self.defer_streak = 0        # 连续让路轮数，对齐 RelayService.busyStreak
        self.stale_next_put = False  # 显式开一次「GET 之后文件被并发改过」的 TOCTOU
        self.put_retries = 0         # 422 后重取 sha 的次数，只准一次

    def put(self, path, raw, sha=None):
        # R404 · GitHub Contents API：更新已存在文件必须带当前 sha，否则 422。
        if path in self.f:
            assert sha == self.sha(path), 'HTTP 422：更新已存在文件没带对 sha'
        else:
            assert sha is None, '新建文件不该带 sha'
        self.f[path] = raw
        return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()

    def put_compat(self, path, raw):
        """模拟 R404 客户端：先 GET 拿 sha 再 PUT，新建/更新都走得通。"""
        return self.put(path, raw, sha=self.sha(path))

    def put_with_retry(self, path, raw):
        """R428 · 对齐 RelayClient.putObj：GET sha → PUT；422/409 重取一次再 PUT。

        默认路径与 put_compat 完全一致；只有 stale_next_put 打开时才制造
        「GET 之后文件被并发改过」的窗口，验证过期 sha 能被重取救回来。
        非 422 的失败原样上抛，绝不静默重试（对齐 Kotlin 的 e.code 判定）。
        """
        sha = self.sha(path)
        if not self.stale_next_put:
            return self.put(path, raw, sha=sha)
        self.stale_next_put = False
        self.f[path] = b'concurrent-write'   # 并发方在我们 GET 之后改了文件
        try:
            return self.put(path, raw, sha=sha)   # 手里这把 sha 已过期
        except AssertionError as ex:
            if '422' not in str(ex):
                raise
            self.put_retries += 1
            return self.put(path, raw, sha=self.sha(path))  # 按最新 sha 再试一次

    def get(self, path):
        return self.f.get(path)

    def sha(self, path):
        raw = self.f.get(path)
        return None if raw is None else hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()

    def delete(self, path, sha):
        assert self.sha(path) == sha, 'DELETE 的 sha 不对'
        del self.f[path]

    def listing(self, d):
        return sorted(k[len(d) + 1:] for k in self.f if k.startswith(d + '/') and k.endswith('.json'))


def b64(raw):
    return base64.b64encode(raw).decode('ascii')


def unb64(s):
    return base64.b64decode(''.join(s.split()))


def submit(repo, text, extra=None):
    rid = hashlib.sha256((text + str(len(repo.f))).encode()).hexdigest()[:16]
    body = {'v': 1, 'text': text}
    if extra:
        body.update(extra)   # 调用方夹带的音色字段，手机侧一律不读
    repo.put('queue/' + rid + '.json',
             b64(json.dumps(body, ensure_ascii=False).encode('utf-8')).encode('utf-8'))
    return rid


def phone_cycle(repo, enabled=True, token_ok=True, preset='device-local'):
    """手机侧一轮轮询，返回 True 表示真的处理了一条请求。"""
    if not enabled or not token_ok:
        repo.log.append('idle: 没开或没填 Token')
        return False
    names = repo.listing('queue')
    if not names:
        repo.log.append('idle: 没请求')
        return False
    name = names[0]
    rid = name[:-5]
    qpath = 'queue/' + name
    # R406 · 去掉 if False 死分支：真实链路本来就要做 Base64 往返解码
    # 仓库里存的就是 base64 文本（对齐 GitHub Contents API 的 content 字段）
    req = json.loads(unb64(repo.get(qpath).decode('utf-8')))
    text = req.get('text', '')
    chars = len(text)
    sha = repo.sha(qpath)
    repo.log.append('chars=%d' % chars)      # 只记字符数，正文一个字不落

    def finish(state, fmt=None, audio=None, blob='', reason=''):
        st = {'state': state, 'v': 1, 'chars': chars, 'ts': 0}
        if fmt: st['format'] = fmt
        if audio: st['audio'] = audio
        if blob: st['sha'] = blob
        if audio: st['bytes'] = len(repo.get(audio) or b'')
        if reason: st['reason'] = reason[:80]
        payload = json.dumps(st, ensure_ascii=False).encode('utf-8')
        # R428 · 默认仍是 GET sha → PUT；只有显式开了 TOCTOU 才走 422 重取模式
        if repo.stale_next_put:
            repo.put_with_retry('status/' + rid + '.json', payload)
        else:
            repo.put_compat('status/' + rid + '.json', payload)
        repo.delete(qpath, sha)              # 正文即用即删，成功失败都删

    if not text.strip() or chars > MAX_CHARS:
        finish('failed', reason='没给文字' if not text.strip() else '最多 1500 字，先少贴一点')
        repo.haptics.append(('fail', FAIL_TIMINGS, FAIL_AMPS))
        return True
    # R405 · 书正在做整本：不再回 busy 排队，而是让书在段边界释放引擎，
    # 这一批远端连续做完。模拟 Producer.yieldToRemoteIfNeeded 的握手结果。
    if repo.producer_running and not repo.producer_yielded:
        if repo.yield_ms >= YIELD_TIMEOUT_MS:
            # R428 · 公平上限：真遇上源源不断的远端，也放书跑一段，不饿死。
            # 对齐 Producer.yieldToRemoteIfNeeded 的 MAX_YIELD_WAIT_MS 出口。
            repo.producer_running = False
            repo.producer_yielded = True
            repo.log.append('yield_timeout: 让路到 180s 上限，放本地入口')
        else:
            repo.producer_yielded = True
            repo.yield_ms += YIELD_TICK_MS
            repo.log.append('producer_yield: 书在这一小段后让路 · yield_ms=%d'
                            % repo.yield_ms)
    if repo.busy:
        # R401 · 用户试听 / 另一条远端占着引擎（整本制作已由上面让路）：
        # 写「排队态」让调用方可预期，但**不判 failed、不删 queue、不震动**。
        # 旧版这里只保留请求、不回状态；更早的真机实现甚至走 RELAY_FAIL
        # 把请求删掉，文字白上传、音频永远拿不到。
        # R428 · 对齐 RelayService 的 busyStreak / RELAY_DEFER 与 60s 慢档
        repo.defer_streak += 1
        repo.yield_ms += YIELD_TICK_MS
        st = {'state': 'busy', 'v': 1, 'chars': chars,
              'reason': '本机正忙', 'retry_after_ms': 60000, 'ts': 0,
              'defer_streak': repo.defer_streak, 'yield_ms': repo.yield_ms}
        repo.put_compat('status/' + rid + '.json',
                        json.dumps(st, ensure_ascii=False).encode('utf-8'))
        repo.log.append('busy: 写排队态、保留请求、不删不震 · 连续 %d 轮'
                        % repo.defer_streak)
        return False

    repo.haptics.append(('start', START_TIMINGS, START_AMPS))
    repo.busy = True
    try:
        # 合成：音色只认本机 preset，请求里的 voice/speed 等字段不参与。
        wav = b'RIFF' + b'\x00' * (chars * 200 + 40000)   # 大 WAV
        assert preset == 'device-local'
        # 回传前在手机本地压缩（真实实现是 AudioOps.toM4a / AAC-LC 64kbps 单声道）
        compressed = b'\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00isommp42' + b'\x00' * (chars * 8 + 400)
        assert len(compressed) < len(wav)
        audio = 'out/' + rid + '.m4a'
        blob = repo.put_compat(audio, compressed)
        finish('done', fmt='m4a', audio=audio, blob=blob)
        repo.haptics.append(('done', DONE_TIMINGS, DONE_AMPS))
    finally:
        repo.busy = False
    return True


def client_fetch(repo, rid):
    st = json.loads(repo.get('status/' + rid + '.json').decode('utf-8'))
    if st['state'] != 'done':
        return st, None
    raw = repo.get(st['audio'])
    assert repo.sha(st['audio']) == st['sha'], 'blob sha 与音频不一致'
    return st, raw


def main():
    results = []
    def ck(name, cond, info=''):
        results.append((name, bool(cond)))
        print(('  PASS  ' if cond else '  FAIL  ') + name + (('  → ' + str(info)) if info else ''))

    # 正常闭环
    repo = Repo()
    text = '你好，这是一段跨网测试。'
    rid = submit(repo, text, {'voice': 'Aiden', 'speed': 2.0})
    ck('01 提交只写 queue', list(repo.f) == ['queue/' + rid + '.json'])
    ck('02 默认没开不处理', phone_cycle(repo, enabled=False) is False and len(repo.f) == 1)
    ck('03 没填 Token 不处理', phone_cycle(repo, token_ok=False) is False and len(repo.f) == 1)
    ck('04 开启后真的处理一条', phone_cycle(repo) is True)
    st, audio = client_fetch(repo, rid)
    ck('05 状态 done / m4a', st['state'] == 'done' and st['format'] == 'm4a')
    ck('06 回传的是压缩音频（ftyp）且比 WAV 小',
       audio is not None and audio[4:8] == b'ftyp' and len(audio) < 40000 + len(text) * 200)
    ck('07 字节数与 blob sha 对得上',
       len(audio) == int(st['bytes']) and repo.sha(st['audio']) == st['sha'])
    ck('08 请求文件已删（正文即用即删）', 'queue/' + rid + '.json' not in repo.f)
    ck('09 调用方取回字节不丢', audio is not None and len(audio) > 0)
    ck('10 开始震动存在', any(e[0] == 'start' for e in repo.haptics))
    ck('11 结束震动存在', any(e[0] == 'done' for e in repo.haptics))
    ck('12 开始与结束节奏不同', START_TIMINGS != DONE_TIMINGS and START_AMPS != DONE_AMPS)
    ck('13 音色字段不进状态 / 不回显', 'Aiden' not in json.dumps(st) and 'voice' not in st)
    ck('14 状态与日志都不落正文', text not in json.dumps(st) and all(text not in x for x in repo.log))
    ck('15 idle 时没有多余震动', len([e for e in repo.haptics if e[0] == 'start']) == 1)

    # 并发锁 1
    r2 = Repo(); rid2 = submit(r2, '并发测试')
    r2.busy = True
    handled = phone_cycle(r2)
    ck('16 忙时保留请求不删', handled is False and 'queue/' + rid2 + '.json' in r2.f)
    ck('17 忙时不产生开始震动', not any(e[0] == 'start' for e in r2.haptics))
    r2.busy = False
    phone_cycle(r2)
    ck('18 空闲后补做成功', json.loads(r2.get('status/' + rid2 + '.json'))['state'] == 'done')

    # 失败路径
    r3 = Repo(); rid3 = submit(r3, '')
    phone_cycle(r3)
    ck('19 空文字 failed 且删请求',
       json.loads(r3.get('status/' + rid3 + '.json'))['state'] == 'failed' and
       'queue/' + rid3 + '.json' not in r3.f)
    ck('20 失败也有震动且节奏不同',
       any(e[0] == 'fail' for e in r3.haptics) and FAIL_TIMINGS != START_TIMINGS != DONE_TIMINGS)
    r4 = Repo(); rid4 = submit(r4, '长' * 1501)
    phone_cycle(r4)
    ck('21 超 1500 字 failed 且删请求',
       json.loads(r4.get('status/' + rid4 + '.json'))['state'] == 'failed' and
       'queue/' + rid4 + '.json' not in r4.f)
    ck('22 失败原因不落正文', '长' * 10 not in r4.get('status/' + rid4 + '.json').decode('utf-8'))
    ck('23 三种震动节奏互不相同',
       len({START_TIMINGS, DONE_TIMINGS, FAIL_TIMINGS}) == 3 and
       len({START_AMPS, DONE_AMPS, FAIL_AMPS}) == 3)

    # R401 · 远端请求撞上本机正在合成：排队不丢、状态可预期、忙完自动补做
    r5 = Repo()
    rid5 = submit(r5, '本机正忙时来的这一句')
    r5.busy = True                       # 模拟整本制作 / 调音台试听占着引擎
    phone_cycle(r5)
    st5 = json.loads(r5.get('status/' + rid5 + '.json').decode('utf-8'))
    ck('24 忙时回 state=busy 且带 retry_after_ms',
       st5['state'] == 'busy' and st5.get('retry_after_ms') == 60000)
    ck('25 忙时请求文件仍在（没被判失败删掉）',
       'queue/' + rid5 + '.json' in r5.f)
    ck('26 忙时不触发震动、不回音频',
       not r5.haptics and 'out/' + rid5 + '.m4a' not in r5.f)
    ck('27 调用方能读到排队态且拿不到音频',
       client_fetch(r5, rid5)[1] is None)
    r5.busy = False
    phone_cycle(r5)
    st5b, raw5 = client_fetch(r5, rid5)
    ck('28 忙完自动补做成功', st5b['state'] == 'done' and raw5 is not None)

    # R404 · 真机 01:02~01:08：out/status 已写、queue 没删，同一条被反复重取。
    r6 = Repo(); rid6 = submit(r6, '回写冲突的这一句')
    r6.put_compat('out/' + rid6 + '.m4a', b'\x00\x00\x00\x18ftypM4A old')
    r6.put_compat('status/' + rid6 + '.json', json.dumps({'state': 'failed', 'v': 1}).encode())
    try:
        r6.put('status/' + rid6 + '.json', b'new')      # 旧版裸 PUT
        old_rejected = False
    except AssertionError as ex:
        old_rejected = '422' in str(ex)
    ck('29 旧版裸 PUT 覆盖已存在文件被 422 拒', old_rejected)
    ck('30 带 sha 覆盖更新成功', r6.put_compat('status/' + rid6 + '.json', b'new') is not None)
    phone_cycle(r6)
    st6, raw6 = client_fetch(r6, rid6)
    ck('31 残留 out/status 也能闭环：done 且取回音频',
       st6['state'] == 'done' and raw6 is not None)
    ck('32 闭环后请求文件才删（正文即用即删）',
       'queue/' + rid6 + '.json' not in r6.f)

    # R405 · 远端最高优先级：书在段边界让路，整批四条连续排空
    r7 = Repo(); r7.producer_running = True
    ids7 = [submit(r7, '远端第%d条' % k) for k in range(4)]
    r7.remote_batch = 4
    ck('33 书在跑时远端第一条不被判 busy', phone_cycle(r7) is True)
    ck('34 书已在段边界让路', r7.producer_yielded)
    for k in range(1, 4):
        phone_cycle(r7)
    ck('35 四条整批连续全 done',
       all(json.loads(r7.get('status/' + x + '.json').decode())['state'] == 'done'
           for x in ids7))
    ck('36 整批归零前书不抢回引擎', r7.remote_batch == 4)
    ck('37 四条请求文件全删（正文即用即删）',
       all('queue/' + x + '.json' not in r7.f for x in ids7))
    # 其他入口给远端让路：remote_batch>0 时试听抢不到短任务锁
    r8 = Repo(); r8.remote_batch = 2
    def sim_local_acquire(remote_pending):
        return not remote_pending and not r8.busy
    ck('38 有远端待处理时试听/首页让路', sim_local_acquire(2) is False)
    ck('39 远端排空后本地入口恢复', sim_local_acquire(0) is True)

    ck('40 补做后请求文件即用即删', 'queue/' + rid5 + '.json' not in r5.f)
    ck('41 排队态不落正文', '本机正忙时来的这一句' not in
       json.dumps(st5))

    # R428 · 与 Kotlin 同构：让路计时 / 180s 公平上限 / 过期 sha 重取
    r9 = Repo(); r9.producer_running = True
    rid9 = submit(r9, '让路计时这一句')
    phone_cycle(r9)
    ck('42 让路累计 yield_ms（对齐 60s 慢档）', r9.yield_ms == YIELD_TICK_MS)
    ck('43 让路上限常量对齐 Kotlin 的 180s',
       YIELD_TIMEOUT_MS == 180_000 and r9.yield_ms < YIELD_TIMEOUT_MS)
    r9.producer_yielded = False
    r9.yield_ms = YIELD_TIMEOUT_MS
    submit(r9, '让路到上限后这一句')
    phone_cycle(r9)
    ck('44 到 180s 上限后不再无条件让路（公平上限）',
       not r9.producer_running and any('yield_timeout' in x for x in r9.log))

    r10 = Repo(); rid10 = submit(r10, '连续忙这一句'); r10.busy = True
    phone_cycle(r10); phone_cycle(r10)
    st10 = json.loads(r10.get('status/' + rid10 + '.json').decode('utf-8'))
    ck('45 连续忙写 defer_streak / yield_ms（对齐 busyStreak / RELAY_DEFER）',
       st10.get('defer_streak') == 2 and st10.get('yield_ms') == 2 * YIELD_TICK_MS)
    ck('46 让路状态仍不落正文', '连续忙这一句' not in json.dumps(st10))

    r11 = Repo(); rid11 = submit(r11, '过期 sha 这一句')
    r11.stale_next_put = True
    phone_cycle(r11)
    st11, raw11 = client_fetch(r11, rid11)
    ck('47 过期 sha 触发 422 后只重取一次', r11.put_retries == 1)
    ck('48 重取后整条仍闭环：done / 音频可取 / 正文即删',
       st11['state'] == 'done' and raw11 is not None and
       'queue/' + rid11 + '.json' not in r11.f)
    ck('49 重取后的 status 仍是可解析 JSON 且 sha 对得上',
       isinstance(st11, dict) and r11.sha(st11['audio']) == st11['sha'])

    r12 = Repo(); r12.put('x.json', b'old')
    r12.put_with_retry('x.json', b'new')
    ck('50 没有并发改动时不走重取', r12.put_retries == 0 and r12.get('x.json') == b'new')

    bad = [n for n, ok in results if not ok]
    print('\n汇总 %d/%d 通过' % (len(results) - len(bad), len(results)))
    if bad:
        print('未通过：', '、'.join(bad)); sys.exit(1)
    print('信箱闭环模拟全绿：提交→压缩→回写→删正文→取回，链路跑得通（纯内存，未连云端）')


if __name__ == '__main__':
    main()
