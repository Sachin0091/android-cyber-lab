package com.cyberlab.android.core

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject

val LabJson = Json {
    ignoreUnknownKeys = true
    explicitNulls = false
    encodeDefaults = true
}

enum class SessionType(val wire: String, val label: String) {
    SCREEN("screen", "Screen sharing"),
    CAMERA("camera", "Camera"),
    MICROPHONE("microphone", "Microphone"),
    LOCATION("location", "Location sharing");

    companion object {
        fun fromWire(v: String): SessionType? = entries.firstOrNull { it.wire == v }
    }
}

@Serializable
data class RegisterRequest(
    @SerialName("enrollment_token") val enrollmentToken: String,
    @SerialName("lab_identifier") val labIdentifier: String,
    @SerialName("display_name") val displayName: String,
    val manufacturer: String,
    val model: String,
    @SerialName("android_version") val androidVersion: String,
    @SerialName("sdk_int") val sdkInt: Int,
    @SerialName("app_version") val appVersion: String,
)

@Serializable
data class RegisterResponse(
    @SerialName("device_id") val deviceId: String,
    @SerialName("device_secret") val deviceSecret: String,
    @SerialName("access_token") val accessToken: String,
    @SerialName("expires_at") val expiresAt: String,
)

@Serializable
data class TokenRequest(
    @SerialName("device_id") val deviceId: String,
    @SerialName("device_secret") val deviceSecret: String,
)

@Serializable
data class TokenResponse(
    @SerialName("access_token") val accessToken: String,
    @SerialName("expires_at") val expiresAt: String,
)

@Serializable
data class Heartbeat(
    @SerialName("battery_level") val batteryLevel: Int? = null,
    val charging: Boolean? = null,
    @SerialName("network_type") val networkType: String? = null,
    @SerialName("storage_free_bytes") val storageFreeBytes: Long? = null,
    @SerialName("storage_total_bytes") val storageTotalBytes: Long? = null,
    @SerialName("app_version") val appVersion: String? = null,
    val permissions: Map<String, String> = emptyMap(),
    val extra: Map<String, String> = emptyMap(),
)

@Serializable
data class HeartbeatResponse(
    val status: String,
    @SerialName("pending_commands") val pendingCommands: Int = 0,
)

@Serializable
data class LabSession(
    val id: String,
    @SerialName("device_id") val deviceId: String,
    @SerialName("session_type") val sessionType: String,
    val status: String,
    @SerialName("initiated_by") val initiatedBy: String,
    @SerialName("requested_by") val requestedBy: String? = null,
    @SerialName("created_at") val createdAt: String,
    @SerialName("started_at") val startedAt: String? = null,
    @SerialName("ended_at") val endedAt: String? = null,
    @SerialName("expires_at") val expiresAt: String,
    @SerialName("end_reason") val endReason: String? = null,
) {
    val type: SessionType? get() = SessionType.fromWire(sessionType)
}

@Serializable
data class MediaItem(
    val id: String,
    @SerialName("original_name") val originalName: String,
    @SerialName("mime_type") val mimeType: String,
    @SerialName("size_bytes") val sizeBytes: Long,
    val status: String,
    val kind: String,
    @SerialName("uploaded_by") val uploadedBy: String? = null,
    @SerialName("created_at") val createdAt: String,
)

@Serializable
data class IceServerDto(
    val urls: List<String>,
    val username: String? = null,
    val credential: String? = null,
)

@Serializable
data class IceConfig(
    @SerialName("ice_servers") val iceServers: List<IceServerDto>,
    @SerialName("ttl_seconds") val ttlSeconds: Int = 0,
)

@Serializable
data class FileEntryDto(
    val name: String,
    @SerialName("size_bytes") val sizeBytes: Long,
    @SerialName("mime_type") val mimeType: String,
    @SerialName("last_modified") val lastModified: String? = null,
    @SerialName("is_directory") val isDirectory: Boolean = false,
)

@Serializable
data class FileListingRequest(
    @SerialName("directory_name") val directoryName: String,
    val entries: List<FileEntryDto>,
)

@Serializable
data class DeviceEvent(
    @SerialName("event_type") val eventType: String,
    val description: String = "",
    @SerialName("session_id") val sessionId: String? = null,
    val data: JsonObject = JsonObject(emptyMap()),
)

/** A dashboard request awaiting the phone user's decision. */
data class ConsentRequest(
    val sessionId: String,
    val type: SessionType,
    val requestedBy: String,
    val deadlineEpochMs: Long,
)
