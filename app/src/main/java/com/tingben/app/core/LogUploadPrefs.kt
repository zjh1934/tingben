package com.tingben.app.core

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.spec.GCMParameterSpec

/**
 * R419 · 日志上传配置。仓库地址明文存，令牌走 AndroidKeystore 的 AES-GCM 密文。
 *
 * 用户口径：「第一次点上传日志要输仓库地址和令牌，后面就不用输了」。
 * 所以：保存过就不再弹表单；令牌轮换时仓库只读带出、令牌框留空＝沿用旧密文；
 * 401 不清配置、不清日志，只把状态翻成「需要重新输入令牌」。
 *
 * 安全边界（研究员 E）：EncryptedSharedPreferences 已弃用，不再新用；
 * 不设 setUserAuthenticationRequired(true)（低频上传会被锁屏认证卡死）；
 * 令牌不进日志、不进 rememberSaveable、不进诊断摘要；
 * 备份排除由 data_extraction_rules.xml 已全量覆盖（sharedpref + file）。
 */
object LogUploadPrefs {

    private const val FILE = "tingben_logupload"
    private const val ALIAS = "tingben_logupload_key"
    private const val ANDROID_KEYSTORE = "AndroidKeyStore"
    private const val TRANSFORM = "AES/GCM/NoPadding"
    private const val TAG_BYTES = 128

    private const val K_OWNER = "owner"
    private const val K_REPO = "repo"
    private const val K_TOKEN = "token_cipher"
    private const val K_SAVED_AT = "saved_at"
    private const val K_LAST_OK = "last_ok_at"
    private const val K_AUTH_BAD = "auth_bad"

    private fun sp(c: Context) =
        c.getSharedPreferences(FILE, Context.MODE_PRIVATE)

    // ── Keystore ────────────────────────────────────────────────────────
    private fun key(): javax.crypto.SecretKey? = try {
        val ks = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        (ks.getEntry(ALIAS, null) as? KeyStore.SecretKeyEntry)?.secretKey
            ?: run {
                val kg = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,
                    ANDROID_KEYSTORE)
                kg.init(KeyGenParameterSpec.Builder(ALIAS,
                    KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256)
                    .build())
                kg.generateKey()
            }
    } catch (_: Throwable) { null }

    private fun encrypt(plain: String): String? {
        // R419 · 必须写块体：表达式体函数里裸 return 真编译会炸（check_structure R187）
        return try {
            val k = key() ?: throw IllegalStateException("no_key")
            val c = Cipher.getInstance(TRANSFORM)
            c.init(Cipher.ENCRYPT_MODE, k)
            val iv = c.iv
            val ct = c.doFinal(plain.toByteArray(Charsets.UTF_8))
            Base64.encodeToString(iv + ct, Base64.NO_WRAP)
        } catch (_: Throwable) { null }
    }

    private fun decrypt(blob: String): String? {
        return try {
            val k = key() ?: throw IllegalStateException("no_key")
            val all = Base64.decode(blob, Base64.NO_WRAP)
            if (all.size <= 12) throw IllegalStateException("bad_iv")
            val c = Cipher.getInstance(TRANSFORM)
            c.init(Cipher.DECRYPT_MODE, k,
                GCMParameterSpec(TAG_BYTES, all.copyOfRange(0, 12)))
            String(c.doFinal(all.copyOfRange(12, all.size)), Charsets.UTF_8)
        } catch (_: Throwable) { null }
    }

    // ── 仓库地址 ────────────────────────────────────────────────────────
    fun owner(c: Context): String = sp(c).getString(K_OWNER, "") ?: ""
    fun repo(c: Context): String = sp(c).getString(K_REPO, "") ?: ""
    fun repoLabel(c: Context): String = owner(c) + "/" + repo(c)

    /**
     * 用户常把整条网页地址粘进来。接受两种写法：
     * `owner/repo` 或 `https://github.com/owner/repo`（可带 .git / 尾斜杠）。
     * 只取前两段，绝不把用户输入直接拼进 API 路径的更外层。
     */
    fun parseRepo(input: String): Pair<String, String>? {
        var s = input.trim()
        if (s.startsWith("http://") || s.startsWith("https://")) {
            s = s.substringAfter("://")
            // 去掉 github.com 前缀，保留 owner/repo
            s = s.substringAfter("github.com/", s)
        }
        s = s.removeSuffix(".git").trim('/')
        val parts = s.split('/')
        if (parts.size < 2) return null
        val o = parts[0].trim(); val r = parts[1].trim()
        val ok = Regex("^[A-Za-z0-9_.-]+$")
        if (o.isEmpty() || r.isEmpty() || !ok.matches(o) || !ok.matches(r)) return null
        return o to r
    }

    // ── 令牌 ────────────────────────────────────────────────────────────
    fun token(c: Context): String =
        decrypt(sp(c).getString(K_TOKEN, "") ?: "")?.trim().orEmpty()

    fun hasToken(c: Context): Boolean = token(c).isNotBlank()

    /**
     * @param newToken 空串 = 沿用旧令牌（只改仓库地址时用）；非空 = 换新令牌。
     * @return false 表示 Keystore 不可用，调用方要提示「本机加密不可用」且不落盘。
     */
    fun save(c: Context, o: String, r: String, newToken: String): Boolean {
        val t = newToken.trim().removeSuffix("\n").removeSuffix("\r")
        if (t.isNotEmpty()) {
            val blob = encrypt(t) ?: return false
            sp(c).edit().putString(K_TOKEN, blob).apply()
        } else if (!hasToken(c)) {
            return false
        }
        sp(c).edit()
            .putString(K_OWNER, o)
            .putString(K_REPO, r)
            .putLong(K_SAVED_AT, System.currentTimeMillis())
            .putBoolean(K_AUTH_BAD, false)
            .apply()
        return true
    }

    /** 保存前先校验（研究员 E：全绿才落盘，失败不落盘也不清用户输入）。 */
    fun configured(c: Context): Boolean =
        owner(c).isNotBlank() && repo(c).isNotBlank() && hasToken(c)

    fun clear(c: Context) {
        sp(c).edit().clear().apply()
        try {
            KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }.deleteEntry(ALIAS)
        } catch (_: Throwable) { }
    }

    // ── 401 状态 ────────────────────────────────────────────────────────
    fun markAuthBad(c: Context) = sp(c).edit().putBoolean(K_AUTH_BAD, true).apply()
    fun authBad(c: Context): Boolean = sp(c).getBoolean(K_AUTH_BAD, false)
    fun clearAuthBad(c: Context) = sp(c).edit().putBoolean(K_AUTH_BAD, false).apply()

    fun markOk(c: Context) = sp(c).edit()
        .putLong(K_LAST_OK, System.currentTimeMillis())
        .putBoolean(K_AUTH_BAD, false).apply()

    fun lastOkAt(c: Context): Long = sp(c).getLong(K_LAST_OK, 0L)

    /** 令牌不回显：只给 UI 一个「是否已配置」的模糊描述。 */
    fun statusText(c: Context): String = when {
        !configured(c) -> "未配置"
        authBad(c) -> "令牌已失效，点此重新输入"
        else -> repoLabel(c) + "（已配置）"
    }
}
