package com.cyberlab.android.rtc

import android.content.Context
import android.util.Log
import android.util.Size
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageProxy
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleOwner
import org.webrtc.CapturerObserver
import org.webrtc.JavaI420Buffer
import org.webrtc.SurfaceTextureHelper
import org.webrtc.VideoCapturer
import org.webrtc.VideoFrame
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors

/**
 * WebRTC [VideoCapturer] backed by CameraX ImageAnalysis.
 * The camera is bound to the foreground service's lifecycle, so it can only run while
 * the visible "camera session" notification is shown and stops when the service stops.
 */
class CameraXCapturer(
    private val lifecycleOwner: LifecycleOwner,
    private val lensFacing: Int = CameraSelector.LENS_FACING_BACK,
) : VideoCapturer {
    private lateinit var context: Context
    private lateinit var observer: CapturerObserver
    private var provider: ProcessCameraProvider? = null
    private var analysis: ImageAnalysis? = null
    private var executor: ExecutorService? = null
    @Volatile private var running = false

    override fun initialize(helper: SurfaceTextureHelper?, ctx: Context, capturerObserver: CapturerObserver) {
        context = ctx.applicationContext
        observer = capturerObserver
    }

    override fun startCapture(width: Int, height: Int, framerate: Int) {
        val exec = Executors.newSingleThreadExecutor().also { executor = it }
        val future = ProcessCameraProvider.getInstance(context)
        future.addListener({
            try {
                val p = future.get().also { provider = it }
                val selector = ResolutionSelector.Builder()
                    .setResolutionStrategy(ResolutionStrategy(Size(width, height), ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER))
                    .build()
                val ia = ImageAnalysis.Builder()
                    .setResolutionSelector(selector)
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .setOutputImageFormat(ImageAnalysis.OUTPUT_IMAGE_FORMAT_YUV_420_888)
                    .build()
                ia.setAnalyzer(exec) { image -> deliver(image) }
                analysis = ia
                val cameraSelector = CameraSelector.Builder().requireLensFacing(lensFacing).build()
                val chosen = if (p.hasCamera(cameraSelector)) cameraSelector else CameraSelector.DEFAULT_FRONT_CAMERA
                p.unbind(ia)
                p.bindToLifecycle(lifecycleOwner, chosen, ia)
                running = true
                observer.onCapturerStarted(true)
            } catch (e: Exception) {
                Log.e(TAG, "camera start failed", e)
                observer.onCapturerStarted(false)
            }
        }, ContextCompat.getMainExecutor(context))
    }

    private fun deliver(image: ImageProxy) {
        try {
            if (!running) return
            val w = image.width
            val h = image.height
            val buffer = JavaI420Buffer.allocate(w, h)
            val (y, u, v) = Triple(image.planes[0], image.planes[1], image.planes[2])
            I420.copy(
                w, h,
                y.buffer, y.rowStride,
                u.buffer, v.buffer, u.rowStride, u.pixelStride,
                buffer.dataY, buffer.strideY,
                buffer.dataU, buffer.strideU,
                buffer.dataV, buffer.strideV,
            )
            val frame = VideoFrame(buffer, image.imageInfo.rotationDegrees, System.nanoTime())
            observer.onFrameCaptured(frame)
            frame.release()
        } catch (e: Exception) {
            Log.w(TAG, "frame conversion failed: ${e.message}")
        } finally {
            image.close()
        }
    }

    override fun stopCapture() {
        running = false
        ContextCompat.getMainExecutor(context).execute {
            analysis?.let { provider?.unbind(it) }
            analysis = null
        }
        executor?.shutdown()
        observer.onCapturerStopped()
    }

    override fun changeCaptureFormat(width: Int, height: Int, framerate: Int) {
        stopCapture()
        startCapture(width, height, framerate)
    }

    override fun dispose() {
        running = false
    }

    override fun isScreencast(): Boolean = false

    companion object {
        private const val TAG = "CameraXCapturer"
    }
}
