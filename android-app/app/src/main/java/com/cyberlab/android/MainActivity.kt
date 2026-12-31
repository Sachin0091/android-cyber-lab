package com.cyberlab.android

import android.Manifest
import android.app.Application
import android.content.Context
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import com.cyberlab.android.core.SessionType
import com.cyberlab.android.ui.LabApp
import com.cyberlab.android.ui.LabTheme
import kotlinx.coroutines.CompletableDeferred

class LabApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        Lab.init(this)
    }
}

/** Actions that need an Activity (system pickers, permission dialogs, MediaProjection consent). */
interface LabActions {
    suspend fun ensurePermissions(perms: List<String>): Map<String, Boolean>
    suspend fun requestScreenCapture(): Intent?
    fun pickMedia()
    fun pickDirectory()
    fun openAppSettings()

    /** Runtime permission + OS consent for a session type. Returns (ok, projectionData). */
    suspend fun prepareSession(type: SessionType): Pair<Boolean, Intent?> {
        val perms = when (type) {
            SessionType.CAMERA -> listOf(Manifest.permission.CAMERA)
            SessionType.MICROPHONE -> listOf(Manifest.permission.RECORD_AUDIO)
            SessionType.LOCATION -> listOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION)
            SessionType.SCREEN -> emptyList()
        }
        if (perms.isNotEmpty()) {
            val result = ensurePermissions(perms)
            val ok = if (type == SessionType.LOCATION) result.values.any { it } else result.values.all { it }
            if (!ok) return false to null
        }
        if (type == SessionType.SCREEN) {
            val data = requestScreenCapture() ?: return false to null
            return true to data
        }
        return true to null
    }
}

class MainActivity : ComponentActivity(), LabActions {
    private var permResult: CompletableDeferred<Map<String, Boolean>>? = null
    private var projResult: CompletableDeferred<Intent?>? = null

    private val permissionLauncher = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { result ->
        Lab.permissions.markRequested(result.keys)
        Lab.refreshLocalState()
        permResult?.complete(result)
    }
    private val projectionLauncher = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        projResult?.complete(if (r.resultCode == RESULT_OK) r.data else null)
    }
    private val mediaPicker = registerForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(20)) { uris: List<Uri> ->
        Lab.media.onPicked(uris)
    }
    private val treePicker = registerForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        Lab.media.onDirectoryPicked(uri)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent { LabTheme { LabApp(this) } }
        val prefs = getSharedPreferences("lab_ui", Context.MODE_PRIVATE)
        if (Build.VERSION.SDK_INT >= 33 && !prefs.getBoolean("asked_notifications", false)) {
            prefs.edit().putBoolean("asked_notifications", true).apply()
            permissionLauncher.launch(arrayOf(Manifest.permission.POST_NOTIFICATIONS))
        }
    }

    override fun onResume() {
        super.onResume()
        Lab.refreshLocalState() // permission may have been changed in system Settings
    }

    override suspend fun ensurePermissions(perms: List<String>): Map<String, Boolean> {
        val d = CompletableDeferred<Map<String, Boolean>>()
        permResult = d
        permissionLauncher.launch(perms.toTypedArray())
        return d.await()
    }

    override suspend fun requestScreenCapture(): Intent? {
        val d = CompletableDeferred<Intent?>()
        projResult = d
        val mpm = getSystemService(MediaProjectionManager::class.java)
        projectionLauncher.launch(mpm.createScreenCaptureIntent()) // Android's own consent dialog
        return d.await()
    }

    override fun pickMedia() {
        mediaPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo))
    }

    override fun pickDirectory() {
        treePicker.launch(null)
    }

    override fun openAppSettings() {
        startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))
    }
}
