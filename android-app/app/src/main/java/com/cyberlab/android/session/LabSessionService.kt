package com.cyberlab.android.session

import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.os.Build
import android.os.Bundle
import android.os.Looper
import android.util.Log
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import androidx.core.content.IntentCompat
import androidx.lifecycle.LifecycleService
import com.cyberlab.android.Lab
import com.cyberlab.android.core.Protocol
import com.cyberlab.android.core.SessionType
import com.cyberlab.android.notifications.Notifications

/**
 * Typed foreground service hosting every approved capture. Android requires a visible,
 * ongoing notification for its whole lifetime; the notification has a Stop action.
 * There is no auto-start, no boot receiver and no background restart.
 */
class LabSessionService : LifecycleService() {
    private val running = linkedMapOf<String, SessionType>()
    private var locationListener: LocationListener? = null
    private var locationSession: String? = null

    override fun onCreate() {
        super.onCreate()
        isRunning = true
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        when (intent?.action) {
            ACTION_START -> start(intent)
            ACTION_STOP -> {
                val id = intent.getStringExtra(EXTRA_SESSION_ID)
                if (id != null) Lab.sessions.stop(id, "stopped from notification") else Lab.sessions.stopAll("stopped from notification")
            }
            ACTION_REMOVE -> intent.getStringExtra(EXTRA_SESSION_ID)?.let { remove(it) }
        }
        if (running.isEmpty() && intent?.action != ACTION_START) stopSelfSafely()
        return START_NOT_STICKY // never resurrect a capture the user did not explicitly start
    }

    private fun fgsType(types: Collection<SessionType>): Int {
        var mask = 0
        types.forEach {
            mask = mask or when (it) {
                SessionType.SCREEN -> ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
                SessionType.CAMERA -> ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA
                SessionType.MICROPHONE -> ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
                SessionType.LOCATION -> ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION
            }
        }
        return mask
    }

    private fun promote() {
        val notification = Notifications.sessionNotification(this, running)
        ServiceCompat.startForeground(this, Notifications.SESSION_NOTIFICATION_ID, notification, fgsType(running.values))
    }

    private fun start(intent: Intent) {
        val id = intent.getStringExtra(EXTRA_SESSION_ID) ?: return
        val type = SessionType.fromWire(intent.getStringExtra(EXTRA_TYPE) ?: "") ?: return
        running[id] = type
        try {
            promote() // must happen BEFORE MediaProjection / camera / mic access (Android 14+)
        } catch (e: Exception) {
            Log.e(TAG, "startForeground failed", e)
            running.remove(id)
            Lab.sessions.onCaptureFailed(id, type, "foreground service not allowed: ${e.javaClass.simpleName}")
            stopSelfSafely()
            return
        }
        try {
            when (type) {
                SessionType.SCREEN -> {
                    val data = IntentCompat.getParcelableExtra(intent, EXTRA_PROJECTION, Intent::class.java)
                        ?: throw IllegalStateException("missing screen-capture consent")
                    val metrics = resources.displayMetrics
                    val scale = minOf(1f, 1280f / maxOf(metrics.widthPixels, metrics.heightPixels))
                    val w = (metrics.widthPixels * scale).toInt() / 2 * 2
                    val h = (metrics.heightPixels * scale).toInt() / 2 * 2
                    val handle = Lab.rtc.startScreenCapture(data, w, h) { Lab.sessions.stop(id, "screen capture stopped by Android") }
                    Lab.sessions.onCaptureReady(id, type, handle)
                }
                SessionType.CAMERA -> Lab.sessions.onCaptureReady(id, type, Lab.rtc.startCameraCapture(this))
                SessionType.MICROPHONE -> Lab.sessions.onCaptureReady(id, type, Lab.rtc.startMicrophone())
                SessionType.LOCATION -> {
                    startLocation(id)
                    Lab.sessions.onCaptureReady(id, type, null)
                }
            }
        } catch (e: Exception) {
            Log.e(TAG, "capture failed", e)
            running.remove(id)
            Lab.sessions.onCaptureFailed(id, type, e.message ?: e.javaClass.simpleName)
            if (running.isEmpty()) stopSelfSafely() else promote()
        }
    }

    @SuppressLint("MissingPermission")
    private fun startLocation(sessionId: String) {
        val fine = ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
        val coarse = ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED
        if (!fine && !coarse) throw SecurityException("location permission not granted")
        val lm = getSystemService(LocationManager::class.java)
        val providers = buildList {
            if (Build.VERSION.SDK_INT >= 31 && lm.hasProvider(LocationManager.FUSED_PROVIDER)) add(LocationManager.FUSED_PROVIDER)
            if (fine && lm.isProviderEnabled(LocationManager.GPS_PROVIDER)) add(LocationManager.GPS_PROVIDER)
            if (lm.isProviderEnabled(LocationManager.NETWORK_PROVIDER)) add(LocationManager.NETWORK_PROVIDER)
        }.distinct()
        if (providers.isEmpty()) throw IllegalStateException("location services are turned off")
        val listener = object : LocationListener {
            override fun onLocationChanged(location: Location) {
                Lab.send(Protocol.location(sessionId, location.latitude, location.longitude, if (location.hasAccuracy()) location.accuracy else null))
            }
            override fun onProviderEnabled(provider: String) {}
            override fun onProviderDisabled(provider: String) {}
            @Deprecated("Deprecated in Java")
            override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) {}
        }
        providers.forEach { lm.requestLocationUpdates(it, 3_000L, 0f, listener, Looper.getMainLooper()) }
        providers.firstNotNullOfOrNull { lm.getLastKnownLocation(it) }?.let { listener.onLocationChanged(it) }
        locationListener = listener
        locationSession = sessionId
    }

    private fun remove(id: String) {
        if (running.remove(id) == null) return
        if (id == locationSession) {
            locationListener?.let { getSystemService(LocationManager::class.java).removeUpdates(it) }
            locationListener = null
            locationSession = null
        }
        if (running.isEmpty()) stopSelfSafely() else promote()
    }

    private fun stopSelfSafely() {
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    override fun onDestroy() {
        isRunning = false
        locationListener?.let { getSystemService(LocationManager::class.java).removeUpdates(it) }
        running.keys.toList().forEach { Lab.sessions.stopLocal(it, "service destroyed") }
        super.onDestroy()
    }

    companion object {
        @Volatile var isRunning = false
            private set
        private const val TAG = "LabSessionService"
        const val ACTION_START = "com.cyberlab.android.session.START"
        const val ACTION_STOP = "com.cyberlab.android.session.STOP"
        const val ACTION_REMOVE = "com.cyberlab.android.session.REMOVE"
        const val EXTRA_SESSION_ID = "session_id"
        const val EXTRA_TYPE = "session_type"
        const val EXTRA_PROJECTION = "projection_data"
    }
}
