package com.hortus.mobile

import android.app.Activity
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.util.Log
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * App 内更新：下载 latest.json 指向的 APK → 校验包名 / 版本码 → 调起系统安装器覆盖安装。
 *
 * 流程：
 * 1) start(url, expectCode)：后台线程下载到 filesDir/update/hortus-update.apk.part，期间回调 onProgress(done, total)；
 * 2) 下完校验（APK 可解析、包名一致、版本码比当前新且与清单一致）后改名成 hortus-update.apk；
 * 3) Android 8+ 没开「安装未知应用」时先跳系统授权页（awaitingGrant），回 onResume 复查，已授权就自动弹安装器；
 * 4) 调起系统安装器（content:// + 临时读授权），用户在系统页点「更新 / 安装」覆盖；
 * 5) 装完进程被系统结束，UpdateRestartReceiver 收到 MY_PACKAGE_REPLACED 重新拉起 MainActivity。
 * 回调 onProgress / onState 可能来自后台线程，调用方自己切主线程。
 */
class UpdateInstaller(
    private val activity: Activity,
    private val onProgress: (Long, Long) -> Unit,
    private val onState: (String, String) -> Unit
) {
    private var busy = false
    private var awaitingGrant = false
    private var pendingFile: File? = null
    @Volatile private var dead = false

    fun start(url: String, expectCode: Int) {
        if (!(url.startsWith("http://") || url.startsWith("https://"))) {
            onState("error", "更新地址要以 http:// 或 https:// 开头")
            return
        }
        if (busy) return
        busy = true
        awaitingGrant = false
        onState("downloading", "正在下载更新包…")
        Thread { downloadThenInstall(url.trim(), expectCode) }.start()
    }

    /** 从系统授权页 / 安装器回到 App 时调：刚去开了「安装未知应用」就自动接着弹安装器。 */
    fun onResume() {
        if (!awaitingGrant) return
        awaitingGrant = false
        if (!canInstall()) {
            onState("need_permission", "还没开启「允许安装未知应用」，点「立即更新」再试一次。")
            return
        }
        val f = pendingFile
        if (f != null && f.exists()) launchInstaller(f)
        else onState("error", "更新包不见了，请重新检查更新。")
    }

    fun destroy() {
        dead = true
    }

    private fun downloadThenInstall(url: String, expectCode: Int) {
        val dir = File(activity.filesDir, "update").apply { mkdirs() }
        val part = File(dir, ApkProvider.UPDATE_APK_NAME + ".part")
        val dest = File(dir, ApkProvider.UPDATE_APK_NAME)
        try {
            safeDelete(dest)
            val (total, got) = download(url, part)
            if (dead) return
            if (got <= 0L) throw RuntimeException("下载到 0 字节")
            if (total > 0L && got != total) throw RuntimeException("下载不完整（$got/$total 字节）")
            verify(part, expectCode)?.let { throw RuntimeException(it) }
            safeDelete(dest)
            if (!part.renameTo(dest)) throw RuntimeException("保存更新包失败")
            activity.runOnUiThread {
                if (dead) return@runOnUiThread
                busy = false
                pendingFile = dest
                if (canInstall()) {
                    launchInstaller(dest)
                } else {
                    awaitingGrant = true
                    onState("permission", "下载完成。请在系统设置里打开「允许来自此来源的应用」，返回后自动弹出安装。")
                    openGrantSettings()
                }
            }
        } catch (t: Throwable) {
            Log.w(TAG, "update failed: ${t.message}")
            safeDelete(part)
            activity.runOnUiThread {
                if (dead) return@runOnUiThread
                busy = false
                onState("error", "更新失败：" + (t.message ?: t.toString()))
            }
        }
    }

    /** GET 下载：手动跟最多 4 次重定向，64KB 缓冲，进度最多 ~8 次/秒（收尾必报一次）。返回 (总长, 已下)。 */
    private fun download(url: String, out: File): Pair<Long, Long> {
        var at = URL(url)
        for (hop in 0..4) {
            val conn = at.openConnection() as HttpURLConnection
            try {
                conn.connectTimeout = 15000
                conn.readTimeout = 20000
                conn.instanceFollowRedirects = false
                conn.setRequestProperty("User-Agent", "HortusMobile/" + BuildConfig.VERSION_NAME)
                val code = conn.responseCode
                if (code in 300..399 && code != 304) {
                    val loc = conn.getHeaderField("Location") ?: throw RuntimeException("重定向缺少 Location")
                    at = URL(at, loc)
                    continue
                }
                if (code != 200) throw RuntimeException("服务器返回 HTTP $code")
                val total = conn.contentLengthLong.coerceAtLeast(-1L)
                return Pair(total, pump(conn, out, total))
            } finally {
                conn.disconnect()
            }
        }
        throw RuntimeException("重定向次数过多")
    }

    private fun pump(conn: HttpURLConnection, out: File, total: Long): Long {
        var got = 0L
        var lastBytes = 0L
        var lastAt = 0L
        conn.inputStream.use { input ->
            out.outputStream().use { output ->
                val buf = ByteArray(64 * 1024)
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    output.write(buf, 0, n)
                    got += n
                    val now = System.currentTimeMillis()
                    val due = got - lastBytes >= 256 * 1024 || (total > 0 && got == total)
                    if (due && now - lastAt >= 120) {
                        lastBytes = got
                        lastAt = now
                        onProgress(got, total)
                    }
                }
            }
        }
        onProgress(got, total)
        return got
    }

    /** 校验下载到的 APK：能解析、包名一致、版本码比当前新且等于清单版本码；通过返回 null，否则返回原因。 */
    private fun verify(file: File, expectCode: Int): String? {
        val pm = activity.packageManager
        val info = try {
            if (Build.VERSION.SDK_INT >= 33) {
                pm.getPackageArchiveInfo(file.absolutePath, PackageManager.PackageInfoFlags.of(0))
            } else {
                @Suppress("DEPRECATION")
                pm.getPackageArchiveInfo(file.absolutePath, 0)
            }
        } catch (t: Throwable) {
            null
        } ?: return "下载的文件不是有效的安装包"
        if (info.packageName != activity.packageName) return "安装包包名不对（${info.packageName}）"
        val archCode = if (Build.VERSION.SDK_INT >= 28) info.longVersionCode
                       else @Suppress("DEPRECATION") info.versionCode.toLong()
        if (archCode <= currentVersionCode()) return "安装包不比当前版本新（版本码 $archCode）"
        if (expectCode > 0 && archCode != expectCode.toLong()) {
            return "安装包版本码 $archCode 与更新清单 $expectCode 不一致"
        }
        return null
    }

    private fun currentVersionCode(): Long = try {
        val info = activity.packageManager.getPackageInfo(activity.packageName, 0)
        if (Build.VERSION.SDK_INT >= 28) info.longVersionCode
        else @Suppress("DEPRECATION") info.versionCode.toLong()
    } catch (t: Throwable) {
        0L
    }

    private fun canInstall(): Boolean =
        Build.VERSION.SDK_INT < 26 || activity.packageManager.canRequestPackageInstalls()

    private fun launchInstaller(file: File) {
        val uri = ApkProvider.uriFor(activity, file)
        val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK
        try {
            activity.startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, APK_MIME).addFlags(flags))
            onState("installer", "已打开系统安装页：点「更新 / 安装」覆盖即可，装完会自动重新打开。")
        } catch (t: Throwable) {
            Log.w(TAG, "installer ACTION_VIEW failed: ${t.message}")
            try {
                activity.startActivity(Intent(Intent.ACTION_INSTALL_PACKAGE).setData(uri).addFlags(flags))
                onState("installer", "已打开系统安装页：点「更新 / 安装」覆盖即可，装完会自动重新打开。")
            } catch (t2: Throwable) {
                Log.w(TAG, "installer fallback failed: ${t2.message}")
                onState("error", "调不起系统安装器：" + (t2.message ?: t2.toString()))
            }
        }
    }

    private fun openGrantSettings() {
        try {
            activity.startActivity(Intent(
                Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:" + activity.packageName)
            ))
        } catch (t: Throwable) {
            Log.w(TAG, "unknown-sources settings unavailable: ${t.message}")
            awaitingGrant = false
            onState("need_permission", "请在系统设置里允许 Hortus 安装应用，然后点「立即更新」重试。")
        }
    }

    private fun safeDelete(f: File) {
        try { if (f.exists()) f.delete() } catch (_: Throwable) { }
    }

    private companion object {
        const val TAG = "HortusMobile"
    }
}