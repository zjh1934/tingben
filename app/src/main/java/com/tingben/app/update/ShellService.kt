package com.tingben.app.update

import android.content.Context
import android.os.ParcelFileDescriptor
import kotlin.system.exitProcess

/** 跑在 Shizuku 提供的 shell 身份进程里：把安装包流给 pm。 */
class ShellService : IShellService.Stub {
    constructor() : super()
    @Suppress("UNUSED_PARAMETER")
    constructor(context: Context) : super()

    override fun install(apk: ParcelFileDescriptor, size: Long): String {
        val p = ProcessBuilder("pm", "install", "-r", "-S", size.toString())
            .redirectErrorStream(true).start()
        ParcelFileDescriptor.AutoCloseInputStream(apk).use { input ->
            p.outputStream.use { input.copyTo(it) }
        }
        val out = p.inputStream.bufferedReader().readText().trim()
        p.waitFor()
        return out
    }

    override fun destroy() { exitProcess(0) }
}
