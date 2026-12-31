package com.cyberlab.android.device

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.BatteryManager
import android.os.Build
import android.os.Environment
import android.os.StatFs
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.cyberlab.android.BuildConfig
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive

/** Non-sensitive device metadata only: no IMEI, serial, Android ID, accounts, contacts or app lists. */
data class DeviceSnapshot(
    val manufacturer: String,
    val model: String,
    val androidVersion: String,
    val sdkInt: Int,
    val securityPatch: String,
    val appVersion: String,
    val batteryLevel: Int?,
    val charging: Boolean?,
    val networkType: String,
    val networkValidated: Boolean,
    val metered: Boolean,
    val storageFree: Long,
    val storageTotal: Long,
)

class DeviceInfoCollector(private val context: Context) {
    fun snapshot(): DeviceSnapshot {
        val battery = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = battery?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = battery?.getIntExtra(BatteryManager.EXTRA_SCALE, -1) ?: -1
        val status = battery?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        val pct = if (level >= 0 && scale > 0) (level * 100 / scale) else null
        val charging = status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL

        val (type, validated, metered) = network()
        val stat = StatFs(Environment.getDataDirectory().path)
        return DeviceSnapshot(
            manufacturer = Build.MANUFACTURER.take(80),
            model = Build.MODEL.take(80),
            androidVersion = Build.VERSION.RELEASE.take(32),
            sdkInt = Build.VERSION.SDK_INT,
            securityPatch = Build.VERSION.SECURITY_PATCH ?: "",
            appVersion = BuildConfig.VERSION_NAME,
            batteryLevel = pct,
            charging = if (battery != null) charging else null,
            networkType = type,
            networkValidated = validated,
            metered = metered,
            storageFree = stat.availableBytes,
            storageTotal = stat.totalBytes,
        )
    }

    private fun network(): Triple<String, Boolean, Boolean> {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return Triple("unknown", false, false)
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.ACCESS_NETWORK_STATE) != PackageManager.PERMISSION_GRANTED) {
            return Triple("unknown", false, false)
        }
        val caps = cm.getNetworkCapabilities(cm.activeNetwork) ?: return Triple("none", false, false)
        val type = when {
            caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN) -> "vpn"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "wifi"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "cellular"
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> "ethernet"
            else -> "other"
        }
        return Triple(
            type,
            caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED),
            !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED),
        )
    }
}

/** Runtime permission states in the backend's vocabulary. */
class PermissionMonitor(private val context: Context) {
    private val prefs = context.getSharedPreferences("lab_permission_requests", Context.MODE_PRIVATE)

    data class Spec(val key: String, val label: String, val permission: String?, val minSdk: Int, val rationale: String)

    val specs = listOf(
        Spec("camera", "Camera", Manifest.permission.CAMERA, 23, "Camera demonstration sessions (CameraX)"),
        Spec("microphone", "Microphone", Manifest.permission.RECORD_AUDIO, 23, "Microphone demonstration sessions"),
        Spec("location_fine", "Precise location", Manifest.permission.ACCESS_FINE_LOCATION, 23, "Location-sharing demonstration"),
        Spec("location_coarse", "Approximate location", Manifest.permission.ACCESS_COARSE_LOCATION, 23, "Location-sharing demonstration"),
        Spec("notifications", "Notifications", if (Build.VERSION.SDK_INT >= 33) Manifest.permission.POST_NOTIFICATIONS else null, 33,
            "Visible session notifications and consent prompts"),
        Spec("read_media_images", "Photos (broad access)", null, 33, "Not requested: the Android Photo Picker needs no permission"),
        Spec("read_media_video", "Videos (broad access)", null, 33, "Not requested: the Android Photo Picker needs no permission"),
        Spec("read_media_visual_user_selected", "Selected photos only", null, 34, "Not requested: the Photo Picker grants per-item access"),
    )

    fun markRequested(permissions: Collection<String>) {
        prefs.edit().apply { permissions.forEach { putBoolean(it, true) } }.apply()
    }

    fun states(): Map<String, String> = specs.associate { spec ->
        spec.key to when {
            spec.key == "notifications" && Build.VERSION.SDK_INT < 33 ->
                if (NotificationManagerCompat.from(context).areNotificationsEnabled()) "granted" else "denied"
            spec.permission == null -> "unavailable"
            ContextCompat.checkSelfPermission(context, spec.permission) == PackageManager.PERMISSION_GRANTED -> "granted"
            prefs.getBoolean(spec.permission, false) -> "denied"
            else -> "not_requested"
        }
    }

    companion object {
        /** Pure diff used for local event reporting + unit tests. */
        fun diff(old: Map<String, String>, new: Map<String, String>): List<Triple<String, String?, String>> =
            new.mapNotNull { (k, v) -> if (old[k] != v) Triple(k, old[k], v) else null }
    }
}

/** The ONLY remote actions the phone supports - fixed, read-only diagnostics. No shell. */
object Diagnostics {
    val ACTIONS = setOf(
        "get_android_version", "get_battery_status", "get_storage_status", "get_device_model", "get_network_info", "check_app_status",
    )

    fun run(action: String, s: DeviceSnapshot, activeSessions: List<String>, foreground: Boolean): Pair<Boolean, Map<String, JsonElement>> {
        fun p(v: Any?): JsonElement = when (v) {
            null -> kotlinx.serialization.json.JsonNull
            is Number -> JsonPrimitive(v)
            is Boolean -> JsonPrimitive(v)
            else -> JsonPrimitive(v.toString())
        }
        val result: Map<String, Any?> = when (action) {
            "get_android_version" -> mapOf("release" to s.androidVersion, "sdk_int" to s.sdkInt, "security_patch" to s.securityPatch)
            "get_battery_status" -> mapOf("level" to s.batteryLevel, "charging" to s.charging)
            "get_storage_status" -> mapOf("free_bytes" to s.storageFree, "total_bytes" to s.storageTotal)
            "get_device_model" -> mapOf("manufacturer" to s.manufacturer, "model" to s.model)
            "get_network_info" -> mapOf("transport" to s.networkType, "validated" to s.networkValidated, "metered" to s.metered)
            "check_app_status" -> mapOf(
                "version" to s.appVersion, "foreground" to foreground, "active_sessions" to activeSessions.joinToString(","),
            )
            else -> return false to mapOf("error" to JsonPrimitive("unsupported action"))
        }
        return true to result.mapValues { p(it.value) }
    }
}
