package com.hortus.mobile

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.hardware.Camera
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Log
import android.util.TypedValue
import android.view.Gravity
import android.view.SurfaceHolder
import android.view.SurfaceView
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.MultiFormatReader
import com.google.zxing.NotFoundException
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.common.HybridBinarizer
import kotlin.math.abs

/**
 * 互联同步扫码页：原生 Camera API 取预览帧，交给 ZXing 解 QR。
 * 只由 MainActivity 在拿到 CAMERA 权限后以 startActivityForResult 拉起；
 * 不依赖 CameraX / AppCompat / Google Play Services，旧机（API 24+）也能用。
 */
class ScanActivity : Activity(), SurfaceHolder.Callback, Camera.PreviewCallback {

    private lateinit var surfaceView: SurfaceView
    private var camera: Camera? = null
    private var previewSize: Camera.Size? = null
    private var torchOn = false
    private var torchSupported = false
    private var torchBtn: TextView? = null

    private val workerThread = HandlerThread("hortus-qr").apply { start() }
    private val worker = Handler(workerThread.looper)
    private val reader = MultiFormatReader().apply {
        setHints(mapOf(
            DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE),
            DecodeHintType.CHARACTER_SET to "UTF-8"
        ))
    }

    @Volatile private var decoding = false
    @Volatile private var finished = false
    private var lastPost = 0L

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        surfaceView = SurfaceView(this)
        root.addView(surfaceView, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT))

        // 顶部：返回 + 标题 + 开灯
        val top = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(12), dp(10), dp(12), dp(10))
        }
        val back = label("‹ 返回", 16f).apply {
            setOnClickListener { finish() }
            setPadding(dp(8), dp(10), dp(12), dp(10))
        }
        val title = label("扫描同步二维码", 16f).apply {
            gravity = Gravity.CENTER
        }
        torchBtn = label("开灯", 14f).apply {
            setPadding(dp(12), dp(10), dp(8), dp(10))
            visibility = if (torchSupported) TextView.VISIBLE else TextView.GONE
            setOnClickListener { toggleTorch() }
        }
        top.addView(back, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        top.addView(title, LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f))
        top.addView(torchBtn, LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT))
        root.addView(top, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT,
            Gravity.TOP or Gravity.START))

        // 中间取景框提示 + 底部操作说明
        val hint = label("对准电脑屏幕上的二维码", 14f).apply {
            gravity = Gravity.CENTER
            setPadding(dp(14), dp(9), dp(14), dp(9))
            setBackgroundColor(0x99000000.toInt())
        }
        root.addView(hint, FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
            Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL).apply {
            bottomMargin = dp(56)
        })
        setContentView(root)
        surfaceView.holder.addCallback(this)
    }

    private fun label(text: String, size: Float) = TextView(this).apply {
        this.text = text
        setTextColor(Color.WHITE)
        setTextSize(TypedValue.COMPLEX_UNIT_SP, size)
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    override fun surfaceCreated(holder: SurfaceHolder) {
        try {
            openCamera(holder)
        } catch (t: Throwable) {
            Log.w(TAG, "camera open failed: ${t.message}")
            finishError("无法打开相机：${t.message ?: "未知错误"}")
        }
    }

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        releaseCamera()
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
        // 预览尺寸在 openCamera 里已设；这里不重复启动，避免部分机型重复 startPreview 报错
    }

    @Suppress("DEPRECATION")
    private fun openCamera(holder: SurfaceHolder) {
        val cam = Camera.open() ?: throw RuntimeException("没有可用摄像头")
        camera = cam
        val params = cam.parameters
        if (params.supportedFocusModes?.contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE) == true) {
            params.focusMode = Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE
        }
        torchSupported = params.supportedFlashModes?.contains(Camera.Parameters.FLASH_MODE_TORCH) == true
        torchBtn?.visibility = if (torchSupported) TextView.VISIBLE else TextView.GONE
        val size = chooseSize(params.supportedPreviewSizes)
        params.setPreviewSize(size.width, size.height)
        previewSize = size
        cam.parameters = params
        val info = Camera.CameraInfo()
        Camera.getCameraInfo(0, info)
        cam.setDisplayOrientation(info.orientation)
        cam.setPreviewDisplay(holder)
        cam.setPreviewCallback(this)
        cam.startPreview()
    }

    @Suppress("DEPRECATION")
    private fun chooseSize(sizes: List<Camera.Size>): Camera.Size {
        val landscape = sizes.filter { it.width >= it.height }
        return landscape.minByOrNull { abs(it.width - 1280) + abs(it.height - 720) }
            ?: sizes.first()
    }

    private fun releaseCamera() {
        val cam = camera ?: return
        camera = null
        try {
            cam.setPreviewCallback(null)
            cam.stopPreview()
        } catch (t: Throwable) {
            Log.w(TAG, "stop preview: ${t.message}")
        }
        try { cam.release() } catch (t: Throwable) { Log.w(TAG, "release camera: ${t.message}") }
    }

    private fun toggleTorch() {
        val cam = camera ?: return
        if (!torchSupported) return
        try {
            val params = cam.parameters
            torchOn = !torchOn
            params.flashMode = if (torchOn) Camera.Parameters.FLASH_MODE_TORCH
                               else Camera.Parameters.FLASH_MODE_OFF
            cam.parameters = params
            torchBtn?.text = if (torchOn) "关灯" else "开灯"
        } catch (t: Throwable) {
            Log.w(TAG, "torch: ${t.message}")
        }
    }

    override fun onPreviewFrame(data: ByteArray?, cam: Camera?) {
        if (data == null || finished || decoding) return
        val size = previewSize ?: return
        val now = SystemClock.elapsedRealtime()
        if (now - lastPost < 140) return
        lastPost = now
        decoding = true
        val copy = data.copyOf()
        val width = size.width
        val height = size.height
        worker.post {
            val text = try {
                decode(copy, width, height)
            } catch (t: Throwable) {
                null
            }
            decoding = false
            if (text != null && !finished) runOnUiThread { finishWith(text) }
        }
    }

    private fun decode(data: ByteArray, width: Int, height: Int): String? {
        val side = minOf(width, height)
        val left = (width - side) / 2
        val top = (height - side) / 2
        val source = PlanarYUVLuminanceSource(data, width, height, left, top, side, side, false)
        val bitmap = BinaryBitmap(HybridBinarizer(source))
        return try {
            reader.decodeWithState(bitmap).text
        } catch (e: NotFoundException) {
            null
        } finally {
            reader.reset()
        }
    }

    private fun finishWith(text: String) {
        if (finished) return
        finished = true
        setResult(RESULT_OK, Intent().putExtra(EXTRA_RESULT, text))
        finish()
    }

    private fun finishError(message: String) {
        if (finished) return
        finished = true
        setResult(RESULT_CANCELED, Intent().putExtra(EXTRA_ERROR, message))
        finish()
    }

    override fun onDestroy() {
        finished = true
        releaseCamera()
        workerThread.quitSafely()
        super.onDestroy()
    }

    companion object {
        private const val TAG = "HortusScan"
        const val EXTRA_RESULT = "scan_result"
        const val EXTRA_ERROR = "scan_error"
    }
}