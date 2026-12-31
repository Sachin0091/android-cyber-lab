package com.cyberlab.android.net

import com.cyberlab.android.core.DeviceEvent
import com.cyberlab.android.core.FileListingRequest
import com.cyberlab.android.core.Heartbeat
import com.cyberlab.android.core.HeartbeatResponse
import com.cyberlab.android.core.IceConfig
import com.cyberlab.android.core.LabJson
import com.cyberlab.android.core.LabSession
import com.cyberlab.android.core.MediaItem
import com.cyberlab.android.core.RegisterRequest
import com.cyberlab.android.core.RegisterResponse
import com.cyberlab.android.core.TokenRequest
import com.cyberlab.android.core.TokenResponse
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.Authenticator
import okhttp3.MediaType
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okio.BufferedSink
import okio.source
import java.io.IOException
import java.io.InputStream
import java.util.concurrent.TimeUnit

class ApiException(val code: Int, message: String) : IOException(message)

/** Supplies device credentials; implemented by the repository (backed by SecureStore). */
interface CredentialProvider {
    val baseUrl: String?
    val deviceId: String?
    val deviceSecret: String?
    var accessToken: String?
}

/**
 * REST client for the lab backend. Device JWTs are short-lived; on HTTP 401 the
 * [Authenticator] transparently exchanges the stored device secret for a new token.
 */
class ApiClient(private val creds: CredentialProvider, client: OkHttpClient? = null) {
    private val json = "application/json".toMediaType()

    val http: OkHttpClient = (client ?: OkHttpClient.Builder().build()).newBuilder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .writeTimeout(120, TimeUnit.SECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .authenticator(Authenticator { _, response ->
            if (response.request.header("X-Lab-Retry") != null) return@Authenticator null
            val path = response.request.url.encodedPath
            if (path.endsWith("/devices/token") || path.endsWith("/devices/register")) return@Authenticator null
            val fresh = try {
                refreshTokenBlocking()
            } catch (e: Exception) {
                null
            } ?: return@Authenticator null
            response.request.newBuilder().header("Authorization", "Bearer $fresh").header("X-Lab-Retry", "1").build()
        })
        .build()

    private fun url(path: String): String = (creds.baseUrl ?: throw ApiException(0, "Server not configured")) + "/api/v1" + path

    private fun authed(path: String): Request.Builder {
        val b = Request.Builder().url(url(path))
        creds.accessToken?.let { b.header("Authorization", "Bearer $it") }
        return b
    }

    private fun Response.bodyOrThrow(): String = use { r ->
        val text = r.body?.string() ?: ""
        if (!r.isSuccessful) {
            val detail = try {
                LabJson.parseToJsonElement(text).jsonObject["detail"]?.jsonPrimitive?.content
            } catch (e: Exception) {
                null
            }
            throw ApiException(r.code, detail ?: "HTTP ${r.code}")
        }
        text
    }

    private suspend fun exec(req: Request): String = withContext(Dispatchers.IO) { http.newCall(req).execute().bodyOrThrow() }

    // ----------------------------------------------------------------- auth
    suspend fun register(body: RegisterRequest): RegisterResponse {
        val req = Request.Builder().url(url("/devices/register")).post(LabJson.encodeToString(body).toRequestBody(json)).build()
        return LabJson.decodeFromString(exec(req))
    }

    fun refreshTokenBlocking(): String {
        val id = creds.deviceId ?: throw ApiException(0, "not enrolled")
        val secret = creds.deviceSecret ?: throw ApiException(0, "not enrolled")
        val req = Request.Builder().url(url("/devices/token"))
            .post(LabJson.encodeToString(TokenRequest(id, secret)).toRequestBody(json)).build()
        val tok = LabJson.decodeFromString<TokenResponse>(http.newCall(req).execute().bodyOrThrow())
        creds.accessToken = tok.accessToken
        return tok.accessToken
    }

    suspend fun refreshToken(): String = withContext(Dispatchers.IO) { refreshTokenBlocking() }

    // ----------------------------------------------------------------- telemetry / events
    suspend fun heartbeat(hb: Heartbeat): HeartbeatResponse {
        val req = authed("/devices/${creds.deviceId}/heartbeat").post(LabJson.encodeToString(hb).toRequestBody(json)).build()
        return LabJson.decodeFromString(exec(req))
    }

    suspend fun event(ev: DeviceEvent) {
        exec(authed("/events").post(LabJson.encodeToString(ev).toRequestBody(json)).build())
    }

    suspend fun iceServers(): IceConfig = LabJson.decodeFromString(exec(authed("/webrtc/ice-servers").get().build()))

    suspend fun sessions(): List<LabSession> = LabJson.decodeFromString(exec(authed("/sessions?limit=50").get().build()))

    suspend fun stopSession(id: String, reason: String) {
        exec(authed("/sessions/$id/stop").post("""{"reason":${LabJson.encodeToString(reason.take(120))}}""".toRequestBody(json)).build())
    }

    // ----------------------------------------------------------------- media / files
    suspend fun upload(
        fileName: String,
        mimeType: String,
        sizeBytes: Long,
        source: String,
        open: () -> InputStream,
        width: Int? = null,
        height: Int? = null,
        durationMs: Long? = null,
    ): MediaItem {
        val body = StreamingBody(mimeType.toMediaType(), sizeBytes, open)
        val multipart = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("source", source)
            .apply {
                width?.let { addFormDataPart("width", it.toString()) }
                height?.let { addFormDataPart("height", it.toString()) }
                durationMs?.let { addFormDataPart("duration_ms", it.toString()) }
            }
            .addFormDataPart("file", fileName, body)
            .build()
        return LabJson.decodeFromString(exec(authed("/media").post(multipart).build()))
    }

    suspend fun shareListing(listing: FileListingRequest) {
        exec(authed("/devices/${creds.deviceId}/file-listings").post(LabJson.encodeToString(listing).toRequestBody(json)).build())
    }

    suspend fun offers(): List<MediaItem> = LabJson.decodeFromString(exec(authed("/devices/me/offers").get().build()))

    /** Streams an offered file; caller copies it into the user-chosen SAF location. */
    suspend fun <T> downloadOffer(id: String, consume: (InputStream) -> T): T = withContext(Dispatchers.IO) {
        http.newCall(authed("/devices/me/offers/$id/download").get().build()).execute().use { r ->
            if (!r.isSuccessful) throw ApiException(r.code, "download failed (${r.code})")
            consume(r.body!!.byteStream())
        }
    }

    private class StreamingBody(private val type: MediaType, private val length: Long, private val open: () -> InputStream) : RequestBody() {
        override fun contentType() = type
        override fun contentLength() = if (length > 0) length else -1
        override fun writeTo(sink: BufferedSink) {
            open().source().use { sink.writeAll(it) }
        }
    }
}
