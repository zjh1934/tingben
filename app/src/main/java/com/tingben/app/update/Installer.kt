package com.tingben.app.update

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.ServiceConnection
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.os.ParcelFileDescriptor
import android.provider.Settings
import android.widget.Toast
import com.tingben.app.BuildConfig
import com.tingben.app.diag.EventLog
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import rikka.shizuku.Shizuku
import java.io.File

/** 两条安装路：有 Shizuku 授权静默装；没有就交给系统安装器确认。 */
object Installer {
    enum class Shizu { NONE, NEEDS_PERMISSION, READY }

    fun shizuku(): Shizu = runCatching {
        when {
            !Shizuku.pingBinder() -> Shizu.NONE
            Shizuku.checkSelfPermission() == PackageManager.PERMISSION_GRANTED -> Shizu.READY
            else -> Shizu.NEEDS_PERMISSION
        }
    }.getOrDefault(Shizu.NONE)

    fun requestShizuku() { runCatching { Shizuku.requestPermission(7) } }

    /** 系统安装器需要「安装未知应用」；没开就带去开关页，返回 false。 */
    fun ensureInstallAllowed(c: Context): Boolean {
        if (c.packageManager.canRequestPackageInstalls()) return true
        c.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
            Uri.parse("package:" + c.packageName)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        Toast.makeText(c, "打开「允许安装应用」，回来再点安装", Toast.LENGTH_LONG).show()
        return false
    }

    /** 返回空串表示已交出去；非空是失败原因。 */
    suspend fun install(c: Context, apk: File): String {
        if (shizuku() == Shizu.READY) {
            val r = runCatching { silent(c, apk) }
            val out = r.getOrElse { it.message ?: it.javaClass.simpleName }
            EventLog.log(EventLog.Kind.ENGINE, "UPDATE_SHIZUKU", EventLog.safe(out))
            if (out.contains("Success")) return ""
            // Shizuku 这条路失败时退回系统安装器
        }
        if (!ensureInstallAllowed(c)) return "还没允许安装应用"
        return runCatching { session(c, apk); "" }
            .getOrElse { "系统安装器没接住：${it.message}" }
    }

    private suspend fun silent(c: Context, apk: File): String {
        val ready = CompletableDeferred<IShellService>()
        val args = Shizuku.UserServiceArgs(
            ComponentName(c.packageName, ShellService::class.java.name))
            .daemon(false).processNameSuffix("shell").version(BuildConfig.VERSION_CODE)
        val conn = object : ServiceConnection {
            override fun onServiceConnected(name: ComponentName?, binder: IBinder?) {
                if (binder != null) ready.complete(IShellService.Stub.asInterface(binder))
            }
            override fun onServiceDisconnected(name: ComponentName?) {}
        }
        Shizuku.bindUserService(args, conn)
        return try {
            val service = withTimeout(15_000) { ready.await() }
            withContext(Dispatchers.IO) {
                ParcelFileDescriptor.open(apk, ParcelFileDescriptor.MODE_READ_ONLY).use {
                    service.install(it, apk.length())
                }
            }
        } finally {
            runCatching { Shizuku.unbindUserService(args, conn, true) }
        }
    }

    private fun session(c: Context, apk: File) {
        val installer = c.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(
            PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(c.packageName)
        // 由本应用装过一次之后，Android 12+ 自我更新可以免确认
        if (Build.VERSION.SDK_INT >= 31) {
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        }
        val id = installer.createSession(params)
        installer.openSession(id).use { s ->
            s.openWrite("shusheng", 0, apk.length()).use { out ->
                apk.inputStream().use { it.copyTo(out) }
                s.fsync(out)
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
            val pi = PendingIntent.getBroadcast(c, id,
                Intent(c, InstallReceiver::class.java), flags)
            s.commit(pi.intentSender)
        }
    }
}

class InstallReceiver : BroadcastReceiver() {
    override fun onReceive(c: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -999)
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            @Suppress("DEPRECATION")
            val confirm = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
            c.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return
        }
        if (status != PackageInstaller.STATUS_SUCCESS) {
            val why = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE).orEmpty()
            EventLog.log(EventLog.Kind.ENGINE, "UPDATE_INSTALL_FAIL", EventLog.safe("$status $why"))
            Toast.makeText(c, "没装上：$why", Toast.LENGTH_LONG).show()
        }
    }
}
