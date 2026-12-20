package com.hortus.mobile

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.drawable.ColorDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.Settings
import android.util.Log
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.TextView
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * 薄壳：起 CPython → 调 app.mobile_entry.start(home, web) → WebView 加载返回的本机地址。
 *
 * 业务全在 Python 后端（与桌面同一份 app/），这里只做四件事：
 * 1) 首次启动（或升级后）把 assets/web 解压到 filesDir/web，作为 GARDEN_WEB_DIR；
 * 2) 数据根 resolveHome()：优先外部共享目录 Documents/Hortus（文件夹同步工具读得到），
 *    不可写就回退私有目录 filesDir/home（首次启用共享目录时把私有旧库整棵拷过去）；
 * 3) 后台线程起 Python 本地服务，数据目录作为 GARDEN_HOME；
 * 4) WebView 加载 http://127.0.0.1:<端口>/index.html?host=mobile；返回键先问前端再退出，
 *    非回环链接交给系统浏览器。
 */
class MainActivity : Activity() {

    private lateinit var webView: WebView
    private lateinit var bootText: TextView
    private lateinit var root: View              // activity_main 根 FrameLayout：Android 15 强制全面屏时由它给系统栏留 padding
    private var lastDarkBars: Boolean? = null    // 页面最近一次上报的深浅主题（null = 还没收到，onResume 不重放）
    private var askedStorage = false
    private var bootStarted = false          // Python 服务只起一次
    private var awaitingAllFiles = false     // 点了「去授权」去了系统设置，回来时看有没有给权限
    private var installer: UpdateInstaller? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // 启动前先按上次主题铺底色：WebView 默认白底 + Python 服务起好前的空白阶段
        // 都靠这一层挡住，否则深色主题会先闪一帧白再变黑。
        val shellPrefs = getSharedPreferences(THEME_PREFS, MODE_PRIVATE)
        val bootKnown = shellPrefs.contains(KEY_THEME_BG)
        val bootDark = shellPrefs.getBoolean(KEY_THEME_DARK, true)
        val bootBg = shellPrefs.getInt(KEY_THEME_BG, NEUTRAL_BG)
        window.setBackgroundDrawable(ColorDrawable(bootBg))
        setContentView(R.layout.activity_main)
        webView = findViewById(R.id.webview)
        bootText = findViewById(R.id.bootText)
        root = findViewById(R.id.root)
        applyBootColors(bootDark, bootBg)
        bootText.setTextColor(if (!bootKnown || bootDark) DARK_TEXT else LIGHT_TEXT)
        // 上次更新留下的安装包（更新成功后进程已被系统重启过）没用了，清掉省 20 MB
        File(filesDir, "update").deleteRecursively()
        installer = UpdateInstaller(
            this,
            onProgress = { done, total -> runOnUiThread { evalUpdate("onProgress", "$done, $total") } },
            onState = { state, msg ->
                runOnUiThread { evalUpdate("onInstallState", JSONObject.quote(state) + ", " + JSONObject.quote(msg)) }
            }
        )
        // Android 15（API 35）起 targetSdk 35 的应用强制 edge-to-edge：页面画到状态栏、系统导航栏、刘海后面，
        // 由 root 的 padding 把 WebView 退回安全区；底栏贴边处的底色由网页上报（setChromeColor）。
        // 更老的系统窗口本来就不铺到系统栏后面（见 BlueStacks API 28 截图），不重复留白。
        if (Build.VERSION.SDK_INT >= 35) {
            window.isNavigationBarContrastEnforced = false
            wireInsets()
        }
        setUpWebView()
        requestOrBoot()
    }

    /** API 35+：WebView 避开状态栏 / 刘海 / 系统导航栏 / 输入法，垫的是根布局的 padding（内容区背景色跟着页面走）。 */
    @android.annotation.SuppressLint("NewApi")
    private fun wireInsets() {
        root.setOnApplyWindowInsetsListener { view, insets ->
            val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
            val ime = insets.getInsets(WindowInsets.Type.ime())
            view.setPadding(bars.left, bars.top, bars.right, maxOf(bars.bottom, ime.bottom))
            insets
        }
        root.requestApplyInsets()
    }

    /** 启动底色落到窗口 / 根布局 / WebView / 启动文字；Python 服务返回带主题的地址后还会再调一次。 */
    private fun applyBootColors(dark: Boolean, bg: Int) {
        window.setBackgroundDrawable(ColorDrawable(bg))
        if (::root.isInitialized) root.setBackgroundColor(bg)
        if (::webView.isInitialized) webView.setBackgroundColor(bg)
        if (::bootText.isInitialized) bootText.setTextColor(if (dark) DARK_TEXT else LIGHT_TEXT)
        lastDarkBars = dark
    }

    /** 状态栏 / 导航栏图标明暗：浅色页用深色图标（APPEARANCE_LIGHT_*），深色页用浅色图标。仅 API 35+ 有意义（见上）。 */
    @android.annotation.SuppressLint("NewApi")
    private fun applyLightBars(dark: Boolean) {
        if (Build.VERSION.SDK_INT < 35) return
        val c = window.insetsController ?: return
        val mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or
            WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
        c.setSystemBarsAppearance(if (dark) 0 else mask, mask)
    }

    private fun setUpWebView() {
        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            mediaPlaybackRequiresUserGesture = false
            cacheMode = WebSettings.LOAD_DEFAULT
            // 手机端按触控排版，禁掉双指缩放与缩放控件，避免误触把页面放大
            setSupportZoom(false)
            builtInZoomControls = false
            displayZoomControls = false
        }
        webView.overScrollMode = View.OVER_SCROLL_NEVER
        webView.addJavascriptInterface(NativeBridge(), "HortusNative")
        webView.webChromeClient = WebChromeClient()
        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val host = request.url.host ?: ""
                if (host == "127.0.0.1" || host == "localhost") return false
                startActivity(Intent(Intent.ACTION_VIEW, request.url))
                return true
            }
        }
    }

    /** Android 6–10 启动前要一次外部存储权限（共享目录用）；问过一次就不追问，拒绝也照常启动（回退私有目录）。
     *  Android 11+ 必须用户去系统设置给「所有文件访问」（MANAGE_EXTERNAL_STORAGE）：没给就弹引导，
     *  用户可选「去授权」或「暂用私有目录」。 */
    private fun requestOrBoot() {
        val legacy = Build.VERSION.SDK_INT in 23..29
            && checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) != PackageManager.PERMISSION_GRANTED
        if (legacy && !askedStorage) {
            askedStorage = true
            requestPermissions(arrayOf(
                Manifest.permission.WRITE_EXTERNAL_STORAGE,
                Manifest.permission.READ_EXTERNAL_STORAGE
            ), REQ_STORAGE)
            return
        }
        if (needAllFilesGuide()) {
            askAllFilesAccess()
            return
        }
        startBootOnce()
    }

    /** Android 11+ 且还没拿到「所有文件访问」时需要引导（「暂用私有目录」后本次不再追问）。 */
    private fun needAllFilesGuide(): Boolean {
        return Build.VERSION.SDK_INT >= 30 && !Environment.isExternalStorageManager()
    }

    private fun askAllFilesAccess() {
        if (isFinishing) return
        AlertDialog.Builder(this)
            .setTitle("需要「所有文件访问」权限")
            .setMessage(
                "Hortus 把笔记存在共享目录 Documents/Hortus，拿到这个权限才能读写它，" +
                    "也才能让 Syncthing 等同步工具把数据带去电脑。\n\n" +
                    "现在不授权会先用 App 私有目录，数据只存在本机、无法同步（以后可在系统设置里再打开）。"
            )
            .setPositiveButton("去授权") { _, _ ->
                awaitingAllFiles = true
                openAllFilesSettings()
            }
            .setNegativeButton("暂用私有目录") { _, _ -> startBootOnce() }
            .setCancelable(false)
            .show()
    }

    private fun openAllFilesSettings() {
        try {
            startActivity(Intent(
                Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                Uri.parse("package:$packageName")
            ))
        } catch (t: Throwable) {
            Log.w(TAG, "per-app all-files settings unavailable: ${t.message}")
            try {
                startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
            } catch (t2: Throwable) {
                Log.w(TAG, "all-files settings unavailable: ${t2.message}")
                awaitingAllFiles = false
                startBootOnce()
            }
        }
    }

    private fun startBootOnce() {
        if (bootStarted) return
        bootStarted = true
        Thread { boot() }.start()
    }

    override fun onResume() {
        super.onResume()
        lastDarkBars?.let { applyLightBars(it) }   // 从后台 / 设置页回来：系统栏图标明暗按页面主题重放一次
        // WebView 的 visibilitychange 在部分机型切回前台不可靠：原生 onResume 直接催一次自动同步。
        if (::webView.isInitialized && bootStarted) {
            webView.evaluateJavascript(
                "(window.Garden && Garden.settingsSyncAuto && Garden.settingsSyncAuto.resume)" +
                    " ? Garden.settingsSyncAuto.resume() : 0",
                null
            )
        }
        installer?.onResume()                      // 从「安装未知应用」授权页回来：已授权就接着调起安装器
        if (!awaitingAllFiles || bootStarted) return
        awaitingAllFiles = false
        if (Build.VERSION.SDK_INT >= 30 && Environment.isExternalStorageManager()) {
            Log.i(TAG, "all-files access granted")
            startBootOnce()
        } else {
            askAllFilesAccess()          // 回来还没授权：再问一次，仍可改选「暂用私有目录」
        }
    }

    override fun onRequestPermissionsResult(
        requestCode: Int, permissions: Array<out String>, grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_STORAGE) startBootOnce()
        if (requestCode == REQ_CAMERA) {
            if (grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                openScanner()
            } else {
                deliverScanResult(JSONObject().put("ok", false)
                    .put("error", "需要相机权限才能扫码，可在系统设置里允许 Hortus 使用相机").toString())
            }
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_SCAN) return
        val text = if (resultCode == RESULT_OK) data?.getStringExtra(ScanActivity.EXTRA_RESULT) else null
        val err = data?.getStringExtra(ScanActivity.EXTRA_ERROR)
        when {
            !text.isNullOrEmpty() -> deliverScanResult(
                JSONObject().put("ok", true).put("text", text).toString())
            !err.isNullOrEmpty() -> deliverScanResult(
                JSONObject().put("ok", false).put("error", err).toString())
            else -> deliverScanResult(JSONObject().put("ok", false).put("cancelled", true).toString())
        }
    }

    /** 切后台：让前端立刻把未落盘的改动写回去（编辑器 / 白板自动保存的兜底），再交给系统暂停。 */
    override fun onPause() {
        if (::webView.isInitialized) {
            webView.evaluateJavascript(
                "(window.Garden && Garden.mobile && Garden.mobile.flush) ? Garden.mobile.flush() : 0",
                null
            )
        }
        super.onPause()
    }

    /** 后台线程：解压前端 → 选数据根 → 起 Python 服务 → 回主线程加载页面。 */
    private fun boot() {
        try {
            val web = extractWeb()
            val home = resolveHome()
            Log.i(TAG, "home: ${home.absolutePath}")
            if (!Python.isStarted()) Python.start(AndroidPlatform(applicationContext))
            val mod = Python.getInstance().getModule("app.mobile_entry")
            val url = mod.callAttr("start", home.absolutePath, web.absolutePath).toString()
            Log.i(TAG, "server ready: $url")
            val dark = url.contains("theme=dark")
            val bg = if (dark) DARK_BG else LIGHT_BG
            // WebView 加载前先按库里主题铺好底色：升级后第一次启动还没有 SharedPreferences 缓存时，
            // 这一步也能避免 WebView 默认白底闪一下。
            getSharedPreferences(THEME_PREFS, MODE_PRIVATE).edit()
                .putBoolean(KEY_THEME_DARK, dark)
                .putInt(KEY_THEME_BG, bg)
                .apply()
            runOnUiThread {
                applyBootColors(dark, bg)
                bootText.visibility = View.GONE
                webView.loadUrl(url)
            }
        } catch (t: Throwable) {
            Log.e(TAG, "boot failed", t)
            runOnUiThread { bootText.text = "启动失败：\n" + (t.message ?: t.toString()) }
        }
    }

    /** 数据根：优先外部共享目录 Documents/Hortus（Syncthing 等文件夹同步读得到）；不可写回退私有目录。 */
    private fun resolveHome(): File {
        val privateHome = File(filesDir, "home").apply { mkdirs() }
        val shared = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOCUMENTS), "Hortus")
        if (Build.VERSION.SDK_INT >= 30 && !Environment.isExternalStorageManager()) {
            Log.i(TAG, "shared home skipped: no MANAGE_EXTERNAL_STORAGE")
            return privateHome
        }
        if (!sharedUsable(shared)) return privateHome
        migrateTo(shared, privateHome)
        return shared
    }

    private fun sharedUsable(dir: File): Boolean {
        return try {
            if (!dir.isDirectory && !dir.mkdirs()) return false
            val probe = File(dir, ".probe")
            probe.writeText("ok")
            probe.delete()
            true
        } catch (t: Throwable) {
            Log.w(TAG, "shared home not writable: ${t.message}")
            false
        }
    }

    /** 共享目录里还没有库、私有目录里有旧库时，整棵拷过去（不删私有那份，留作回退）。 */
    private fun migrateTo(shared: File, privateHome: File) {
        val sharedGarden = File(shared, "data/garden.json")
        val privateGarden = File(privateHome, "data/garden.json")
        if (sharedGarden.exists() || !privateGarden.exists()) return
        copyTree(privateHome, shared)
        Log.i(TAG, "migrated private home -> shared")
    }

    private fun copyTree(src: File, dest: File) {
        try {
            if (src.isDirectory) {
                dest.mkdirs()
                src.listFiles()?.forEach { child -> copyTree(child, File(dest, child.name)) }
            } else if (src.isFile) {
                dest.parentFile?.mkdirs()
                src.inputStream().use { input -> dest.outputStream().use { input.copyTo(it) } }
            }
        } catch (t: Throwable) {
            Log.w(TAG, "copy ${src.name} failed: ${t.message}")
        }
    }

    /** 把 assets/web 递归拷到 filesDir/web；APP 升级后（lastUpdateTime 变了）重新解压。 */
    private fun extractWeb(): File {
        val dest = File(filesDir, "web")
        val marker = File(filesDir, ".web-version")
        val stamp = packageManager.getPackageInfo(packageName, 0).lastUpdateTime.toString()
        if (marker.exists() && marker.readText() == stamp) return dest
        if (dest.exists()) dest.deleteRecursively()
        copyAssetDir("web", dest)
        marker.writeText(stamp)
        return dest
    }

    private fun copyAssetDir(path: String, dest: File) {
        val kids = assets.list(path) ?: return
        if (kids.isEmpty()) {
            try {
                dest.parentFile?.mkdirs()
                assets.open(path).use { input -> dest.outputStream().use { input.copyTo(it) } }
            } catch (e: Exception) {
                Log.w(TAG, "skip asset $path: ${e.message}")
            }
            return
        }
        dest.mkdirs()
        for (kid in kids) copyAssetDir("$path/$kid", File(dest, kid))
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (!::webView.isInitialized) {
            super.onBackPressed()
            return
        }
        // 先问前端：抽屉 / 设置面板开着就由壳内关掉（js/mobile.js::handleBack 回 true），
        // 回了别的（页面没就绪 / 没浮层）再走 WebView 历史或退出。
        webView.evaluateJavascript(
            "(window.Garden && Garden.mobile && Garden.mobile.handleBack)" +
                " ? String(Garden.mobile.handleBack()) : 'false'"
        ) { result ->
            if (result != "\"true\"" && result != "true") {
                if (webView.canGoBack()) webView.goBack() else super.onBackPressed()
            }
        }
    }

    override fun onDestroy() {
        installer?.destroy()
        if (Python.isStarted()) {
            Thread {
                try {
                    Python.getInstance().getModule("app.mobile_entry").callAttr("stop")
                } catch (t: Throwable) {
                    Log.w(TAG, "stop failed", t)
                }
            }.start()
        }
        if (::webView.isInitialized) webView.destroy()
        super.onDestroy()
    }

    /* ---------------- 检查更新（前端 js/components/update-check.js） ---------------- */

    /** 注入到 WebView 的 window.HortusNative：版本号、更新清单地址（SharedPreferences，默认取构建参数
     *  hortusUpdateUrl → BuildConfig.UPDATE_URL）、后台拉清单比版本、App 内下载并调系统安装器覆盖安装。 */
    inner class NativeBridge {
        @JavascriptInterface
        fun versionName(): String = appVersionName()

        @JavascriptInterface
        fun versionCode(): Int = appVersionCode()

        @JavascriptInterface
        fun updateUrl(): String = updatePrefs().getString(KEY_UPDATE_URL, null) ?: BuildConfig.UPDATE_URL

        @JavascriptInterface
        fun setUpdateUrl(url: String) {
            updatePrefs().edit().putString(KEY_UPDATE_URL, url.trim()).apply()
        }

        @JavascriptInterface
        fun checkUpdate() {
            val url = updateUrl().trim()
            if (url.isEmpty()) {
                deliverUpdateResult(errorJson("先填更新地址"))
                return
            }
            Thread { deliverUpdateResult(fetchUpdate(url)) }.start()
        }

        /** App 内更新（UpdateInstaller）：后台下载清单里的 APK → 校验包名/版本 → 调系统安装器覆盖；
         *  进度与状态经 Garden.update.onProgress / onInstallState 回传前端。 */
        @JavascriptInterface
        fun downloadAndInstall(url: String, versionCode: Int) {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                installer?.start(url, versionCode)
            }
        }

        @JavascriptInterface
        fun openUrl(url: String): Boolean {
            val target = url.trim()
            if (!(target.startsWith("http://") || target.startsWith("https://"))) return false
            return try {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(target)))
                true
            } catch (t: Throwable) {
                Log.w(TAG, "open url failed: ${t.message}")
                false
            }
        }

        /** 页面（js/mobile.js::syncChrome）上报 body 底色与深浅主题：记住当前主题供下次
         *  启动首帧使用；同时把根布局 / WebView 换成页面色，并按主题切系统栏图标明暗。
         *  css 形如 "rgb(247, 245, 239)" / "rgba(...)"；解析不了按深浅主题取兜底色。 */
        @JavascriptInterface
        fun setChromeColor(css: String, dark: Boolean) {
            val rgb = parseCssRgb(css)
            val color = if (rgb != null) Color.rgb(rgb[0], rgb[1], rgb[2])
                else if (dark) DARK_BG else LIGHT_BG
            // 内存里马上更新，下次进程启动时 onCreate 直接读这份缓存铺底
            getSharedPreferences(THEME_PREFS, MODE_PRIVATE).edit()
                .putBoolean(KEY_THEME_DARK, dark)
                .putInt(KEY_THEME_BG, color)
                .apply()
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                lastDarkBars = dark
                if (::root.isInitialized) root.setBackgroundColor(color)
                if (::webView.isInitialized) webView.setBackgroundColor(color)
                applyLightBars(dark)
            }
        }

        /** 给 js/boot-theme.js 首帧同步读取上次主题（不依赖随机端口下的 localStorage）。 */
        @JavascriptInterface
        fun bootTheme(): String {
            val dark = getSharedPreferences(THEME_PREFS, MODE_PRIVATE)
                .getBoolean(KEY_THEME_DARK, false)
            return if (dark) "dark" else "light"
        }

        /** 互联同步扫码：前端「扫码配对电脑」按钮调用；无相机权限先申请，再拉起 ScanActivity。 */
        @JavascriptInterface
        fun scanQr() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
                    requestPermissions(arrayOf(Manifest.permission.CAMERA), REQ_CAMERA)
                    return@runOnUiThread
                }
                openScanner()
            }
        }
    }

    private fun openScanner() {
        try {
            startActivityForResult(Intent(this, ScanActivity::class.java), REQ_SCAN)
        } catch (t: Throwable) {
            Log.w(TAG, "open scanner failed: ${t.message}")
            deliverScanResult(JSONObject().put("ok", false)
                .put("error", "无法打开相机：${t.message ?: "未知错误"}").toString())
        }
    }

    /** 扫码结果回前端：Garden.settingsSync.onScanResult(<json 字符串>)。 */
    private fun deliverScanResult(json: String) {
        runOnUiThread {
            if (isFinishing || isDestroyed || !::webView.isInitialized) return@runOnUiThread
            webView.evaluateJavascript(
                "(window.Garden && Garden.settingsSync && Garden.settingsSync.onScanResult)" +
                    " ? Garden.settingsSync.onScanResult(" + JSONObject.quote(json) + ") : 0",
                null
            )
        }
    }

    private val rgbRe = Regex("rgba?\\(\\s*(\\d{1,3})\\s*,\\s*(\\d{1,3})\\s*,\\s*(\\d{1,3})")

    private fun parseCssRgb(css: String): IntArray? {
        val m = rgbRe.find(css) ?: return null
        return intArrayOf(
            m.groupValues[1].toInt().coerceIn(0, 255),
            m.groupValues[2].toInt().coerceIn(0, 255),
            m.groupValues[3].toInt().coerceIn(0, 255)
        )
    }

    private fun updatePrefs() = getSharedPreferences("hortus", MODE_PRIVATE)

    private fun appVersionName(): String = try {
        packageManager.getPackageInfo(packageName, 0).versionName ?: ""
    } catch (t: Throwable) {
        ""
    }

    private fun appVersionCode(): Int = try {
        val info = packageManager.getPackageInfo(packageName, 0)
        if (Build.VERSION.SDK_INT >= 28) info.longVersionCode.toInt()
        else @Suppress("DEPRECATION") info.versionCode
    } catch (t: Throwable) {
        0
    }

    /** 把结果 JSON 回给前端：Garden.update.onResult(<json 字符串>)；WebView 只能在主线程碰。 */
    private fun deliverUpdateResult(json: String) {
        runOnUiThread {
            if (isFinishing || isDestroyed || !::webView.isInitialized) return@runOnUiThread
            webView.evaluateJavascript(
                "(window.Garden && Garden.update && Garden.update.onResult)" +
                    " ? Garden.update.onResult(" + JSONObject.quote(json) + ") : 0",
                null
            )
        }
    }

    /** 调 Garden.update.<fn>(<args>)，如 onProgress(1, 2) / onInstallState("installer", "…")；主线程调用。 */
    private fun evalUpdate(fn: String, args: String) {
        if (isFinishing || isDestroyed || !::webView.isInitialized) return
        webView.evaluateJavascript(
            "(window.Garden && Garden.update && Garden.update.$fn)" +
                " ? Garden.update.$fn($args) : 0",
            null
        )
    }

    private fun errorJson(message: String): String =
        JSONObject().put("status", "error").put("message", message).toString()

    /** 拉更新清单并和本机 versionCode 比。清单字段：versionCode / versionName / url（必填），notes、size 可选；
     *  同时兼容 snake_case（version_code / version_name / apk_url / download_url / changelog）。 */
    private fun fetchUpdate(url: String): String {
        val current = appVersionName()
        val currentCode = appVersionCode()
        if (!(url.startsWith("http://") || url.startsWith("https://"))) {
            return errorJson("更新地址要以 http:// 或 https:// 开头")
        }
        val body = try {
            httpGetText(url)
        } catch (t: Throwable) {
            Log.w(TAG, "update check failed: ${t.message}")
            return errorJson("连不上更新地址：" + (t.message ?: t.toString()))
        }
        val meta = try {
            JSONObject(body)
        } catch (t: Throwable) {
            return errorJson("更新清单不是合法的 JSON")
        }
        val code = firstInt(meta, "versionCode", "version_code")
        val name = firstString(meta, "versionName", "version_name")
        val apk = firstString(meta, "url", "apk_url", "download_url")
        if (code == null || apk.isNullOrEmpty()) {
            return errorJson("更新清单缺少 versionCode 或 url")
        }
        return try {
            val out = JSONObject()
                .put("current", current)
                .put("currentCode", currentCode)
                .put("versionCode", code)
                .put("versionName", name ?: "")
            if (code <= currentCode) {
                out.put("status", "latest").toString()
            } else {
                out.put("status", "new")
                    .put("url", apk)
                    .put("notes", firstString(meta, "notes", "changelog") ?: "")
                    .put("size", firstLong(meta, "size", "size_bytes") ?: 0L)
                    .toString()
            }
        } catch (t: Throwable) {
            errorJson("更新清单解析失败")
        }
    }

    /** GET 文本：手动跟最多 3 次重定向，8s 连接 / 8s 读取超时，只读前 128K 字符。 */
    private fun httpGetText(url: String): String {
        var at = URL(url)
        for (hop in 0..3) {
            val conn = at.openConnection() as HttpURLConnection
            try {
                conn.connectTimeout = 8000
                conn.readTimeout = 8000
                conn.instanceFollowRedirects = false
                conn.setRequestProperty("Accept", "application/json")
                val code = conn.responseCode
                if (code in 300..399 && code != 304) {
                    val loc = conn.getHeaderField("Location") ?: throw RuntimeException("重定向缺少 Location")
                    at = URL(at, loc)
                    continue
                }
                if (code != 200) throw RuntimeException("服务器返回 HTTP $code")
                val reader = conn.inputStream.bufferedReader(Charsets.UTF_8)
                val sb = StringBuilder()
                val buf = CharArray(4096)
                reader.use {
                    while (sb.length < MAX_MANIFEST_CHARS) {
                        val n = it.read(buf)
                        if (n < 0) break
                        sb.append(buf, 0, n)
                    }
                }
                return sb.toString()
            } finally {
                conn.disconnect()
            }
        }
        throw RuntimeException("重定向次数过多")
    }

    private fun firstString(o: JSONObject, vararg keys: String): String? {
        for (k in keys) {
            if (!o.has(k) || o.isNull(k)) continue
            val s = o.optString(k).trim()
            if (s.isNotEmpty()) return s
        }
        return null
    }

    private fun firstInt(o: JSONObject, vararg keys: String): Int? {
        for (k in keys) {
            if (!o.has(k) || o.isNull(k)) continue
            val n = when (val v = o.opt(k)) {
                is Number -> v.toInt()
                is String -> v.trim().toIntOrNull()
                else -> null
            }
            if (n != null) return n
        }
        return null
    }

    private fun firstLong(o: JSONObject, vararg keys: String): Long? {
        for (k in keys) {
            if (!o.has(k) || o.isNull(k)) continue
            val n = when (val v = o.opt(k)) {
                is Number -> v.toLong()
                is String -> v.trim().toLongOrNull()
                else -> null
            }
            if (n != null) return n
        }
        return null
    }

    private companion object {
        const val TAG = "HortusMobile"
        const val REQ_STORAGE = 41
        const val REQ_CAMERA = 42
        const val REQ_SCAN = 43
        const val KEY_UPDATE_URL = "update_url"
        const val MAX_MANIFEST_CHARS = 128 * 1024
        const val THEME_PREFS = "hortus_shell"
        const val KEY_THEME_DARK = "boot_dark"
        const val KEY_THEME_BG = "boot_bg"
        const val DARK_BG = 0xFF17191F.toInt()
        const val LIGHT_BG = 0xFFF6F6F4.toInt()
        const val DARK_TEXT = 0xFFE6E6E3.toInt()
        const val LIGHT_TEXT = 0xFF1F1F1F.toInt()
        const val NEUTRAL_BG = 0xFF2B2B2B.toInt()
    }
}