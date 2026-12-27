package com.tingben.app.update

import android.content.Context
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.os.Build
import com.tingben.app.BuildConfig
import com.tingben.app.diag.EventLog
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/** 版本信息读 version.json，安装包走固定直链 shusheng.apk。 */
object Updater {
    private const val PATH = "gh/zjh1934/ting-ben-apk@main"
    private val HOSTS = listOf("cdn.jsdelivr.net", "fastly.jsdelivr.net", "gcore.jsdelivr.net")
    private const val FIXED_APK = "shusheng.apk"

    data class Release(val version: String, val size: Long, val sha256: String,
                       val file: String, val notes: String, val host: String)

    sealed interface State {
        data object Idle : State
        data object Checking : State
        data object Latest : State
        data class Available(val release: Release) : State
        data class Downloading(val release: Release, val percent: Int) : State
        data class Installing(val release: Release) : State
        data class Failed(val why: String, val release: Release? = null) : State
    }

    private val _state = MutableStateFlow<State>(State.Idle)
    val state: StateFlow<State> = _state

    private fun prefs(c: Context) = c.getSharedPreferences("update", Context.MODE_PRIVATE)

    fun newer(remote: String, local: String = BuildConfig.VERSION_NAME): Boolean {
        fun parts(s: String) = s.trim().trimStart('v').substringBefore('-')
            .split('.').map { it.toIntOrNull() ?: 0 }
        val a = parts(remote); val b = parts(local)
        for (i in 0 until maxOf(a.size, b.size)) {
            val d = (a.getOrElse(i) { 0 }) - (b.getOrElse(i) { 0 })
            if (d != 0) return d > 0
        }
        return false
    }

    /** 一天自动查一次（留 4 小时余量，免得总赶不上点）。 */
    fun due(c: Context): Boolean =
        System.currentTimeMillis() - prefs(c).getLong("checked", 0L) > 20 * 3600_000L

    suspend fun check(c: Context, quiet: Boolean = false): Release? = withContext(Dispatchers.IO) {
        if (_state.value is State.Downloading || _state.value is State.Installing) return@withContext null
        if (!quiet) _state.value = State.Checking
        for (host in HOSTS) {
            val r = runCatching {
                val j = JSONObject(open("https://$host/$PATH/version.json").use {
                    it.readBytes().toString(Charsets.UTF_8)
                })
                Release(j.getString("version"), j.getLong("size"), j.getString("sha256"),
                    j.getString("file"), j.optString("notes"), host)
            }.getOrNull() ?: continue
            prefs(c).edit().putLong("checked", System.currentTimeMillis()).apply()
            val fresh = newer(r.version)
            _state.value = if (fresh) State.Available(r) else State.Latest
            EventLog.log(EventLog.Kind.ENGINE, "UPDATE_CHECK",
                "remote=${r.version} local=${BuildConfig.VERSION_NAME} host=$host")
            return@withContext r
        }
        if (!quiet) _state.value = State.Failed("连不上更新地址，检查网络后再试")
        null
    }

    suspend fun downloadAndInstall(c: Context, r: Release) {
        val apk = File(c.cacheDir, "update.apk")
        _state.value = State.Downloading(r, 0)
        val ok = withContext(Dispatchers.IO) {
            // 固定直链优先；CDN 缓存还没刷新时改取带版本号的那一份
            listOf(FIXED_APK, r.file).any { name ->
                runCatching {
                    download("https://${r.host}/$PATH/$name", apk, r.size) { p ->
                        _state.value = State.Downloading(r, p)
                    }
                    sha256(apk) == r.sha256
                }.getOrDefault(false)
            }
        }
        if (!ok) { _state.value = State.Failed("下载不完整，稍后再试", r); return }
        if (!sameApp(c, apk)) { _state.value = State.Failed("安装包签名对不上，已丢弃", r); return }
        _state.value = State.Installing(r)
        val err = Installer.install(c, apk)
        if (err.isNotEmpty()) _state.value = State.Failed(err, r)
    }

    private fun open(url: String) = (URL(url).openConnection() as HttpURLConnection).run {
        connectTimeout = 8000
        readTimeout = 20000
        setRequestProperty("Cache-Control", "no-cache")
        check(responseCode == 200) { "HTTP $responseCode" }
        inputStream
    }

    private fun download(url: String, to: File, size: Long, progress: (Int) -> Unit) {
        open(url).use { input ->
            to.outputStream().use { out ->
                val buf = ByteArray(64 * 1024)
                var got = 0L
                var last = -1
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    out.write(buf, 0, n)
                    got += n
                    val p = if (size > 0) (got * 100 / size).toInt().coerceIn(0, 100) else 0
                    if (p != last) { last = p; progress(p) }
                }
            }
        }
    }

    private fun sha256(f: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        f.inputStream().use { s ->
            val buf = ByteArray(64 * 1024)
            while (true) { val n = s.read(buf); if (n < 0) break; md.update(buf, 0, n) }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    /** 装之前核对包名和签名，和自己对不上的一律不装。 */
    private fun sameApp(c: Context, apk: File): Boolean {
        val pm = c.packageManager
        @Suppress("DEPRECATION")
        val flags = if (Build.VERSION.SDK_INT >= 28) PackageManager.GET_SIGNING_CERTIFICATES
                    else PackageManager.GET_SIGNATURES
        val theirs = pm.getPackageArchiveInfo(apk.path, flags) ?: return false
        if (theirs.packageName != c.packageName) return false
        fun signers(p: PackageInfo): Set<String>? =
            @Suppress("DEPRECATION")
            (if (Build.VERSION.SDK_INT >= 28) p.signingInfo?.apkContentsSigners else p.signatures)
                ?.map { it.toCharsString() }?.toSet()
        val a = signers(theirs)
        val b = signers(pm.getPackageInfo(c.packageName, flags))
        // 个别系统读不到包里的签名，系统安装器仍会拒绝签名不符的覆盖安装
        return a == null || b == null || a == b
    }
}
