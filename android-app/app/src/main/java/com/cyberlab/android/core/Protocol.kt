package com.cyberlab.android.core

import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * WebSocket protocol shared with the FastAPI backend (app/websocket/protocol.py).
 * Inbound messages are parsed defensively: anything unexpected becomes [Inbound.Unknown].
 */
sealed interface Inbound {
    data class Hello(val deviceId: String, val sessions: List<LabSession>) : Inbound
    data class SessionRequest(val sessionId: String, val type: SessionType, val requestedBy: String, val deadlineMs: Long) : Inbound
    data class SessionActive(val session: LabSession) : Inbound
    data class SessionCreated(val clientRef: String, val session: LabSession) : Inbound
    data class SessionError(val sessionId: String?, val clientRef: String?, val error: String) : Inbound
    data class SessionStop(val sessionId: String, val reason: String) : Inbound
    data class ViewerJoined(val sessionId: String) : Inbound
    data class ViewerLeft(val sessionId: String) : Inbound
    data class Answer(val sessionId: String, val sdp: String) : Inbound
    data class Ice(val sessionId: String, val candidate: String, val sdpMid: String?, val sdpMLineIndex: Int) : Inbound
    data class Command(val commandId: String, val action: String) : Inbound
    data class FileOffer(val media: MediaItem) : Inbound
    data object DeviceRevoked : Inbound
    data object Pong : Inbound
    data class Error(val error: String) : Inbound
    data class Unknown(val type: String) : Inbound
}

object Protocol {
    private fun JsonObject.str(k: String): String? = (this[k] as? JsonPrimitive)?.contentOrNull

    fun parse(text: String): Inbound {
        val obj = try {
            LabJson.parseToJsonElement(text).jsonObject
        } catch (e: Exception) {
            return Inbound.Error("unparseable message")
        }
        val type = obj.str("type") ?: return Inbound.Unknown("")
        return try {
            when (type) {
                "hello" -> Inbound.Hello(
                    obj.str("device_id") ?: "",
                    (obj["sessions"] as? kotlinx.serialization.json.JsonArray)?.map { LabJson.decodeFromJsonElement<LabSession>(it) } ?: emptyList(),
                )
                "session.request" -> {
                    val st = SessionType.fromWire(obj.str("session_type") ?: "") ?: return Inbound.Unknown(type)
                    val deadline = obj.str("consent_deadline")?.let { parseInstantMs(it) } ?: (System.currentTimeMillis() + 90_000)
                    Inbound.SessionRequest(obj.str("session_id")!!, st, obj.str("requested_by") ?: "lab operator", deadline)
                }
                "session.active" -> Inbound.SessionActive(LabJson.decodeFromJsonElement(obj["session"]!!))
                "session.created" -> Inbound.SessionCreated(obj.str("client_ref") ?: "", LabJson.decodeFromJsonElement(obj["session"]!!))
                "session.error" -> Inbound.SessionError(obj.str("session_id"), obj.str("client_ref"), obj.str("error") ?: "error")
                "session.stop" -> Inbound.SessionStop(obj.str("session_id")!!, obj.str("reason") ?: "stopped")
                "webrtc.viewer_joined" -> Inbound.ViewerJoined(obj.str("session_id")!!)
                "webrtc.viewer_left" -> Inbound.ViewerLeft(obj.str("session_id")!!)
                "webrtc.answer" -> Inbound.Answer(obj.str("session_id")!!, obj.str("sdp")!!)
                "webrtc.ice" -> {
                    val c = obj["candidate"]!!.jsonObject
                    Inbound.Ice(
                        obj.str("session_id")!!,
                        c.str("candidate") ?: "",
                        c.str("sdpMid"),
                        (c["sdpMLineIndex"] as? JsonPrimitive)?.intOrNull ?: 0,
                    )
                }
                "command" -> Inbound.Command(obj.str("command_id")!!, obj.str("action")!!)
                "file.offer" -> Inbound.FileOffer(LabJson.decodeFromJsonElement(obj["media"]!!))
                "device.revoked" -> Inbound.DeviceRevoked
                "pong" -> Inbound.Pong
                "error" -> Inbound.Error(obj.str("error") ?: "error")
                else -> Inbound.Unknown(type)
            }
        } catch (e: Exception) {
            Inbound.Error("malformed $type")
        }
    }

    /** Accepts "2026-01-01T10:00:00+00:00", "...Z" and naive UTC timestamps. */
    fun parseInstantMs(iso: String): Long? = try {
        java.time.OffsetDateTime.parse(iso).toInstant().toEpochMilli()
    } catch (e: Exception) {
        try {
            java.time.LocalDateTime.parse(iso).toInstant(java.time.ZoneOffset.UTC).toEpochMilli()
        } catch (e2: Exception) {
            null
        }
    }

    // ------------------------------------------------------------------ outbound
    fun heartbeat(hb: Heartbeat): String = buildJsonObject {
        put("type", "heartbeat")
        put("data", LabJson.encodeToJsonElement(hb))
    }.toString()

    fun event(ev: DeviceEvent): String = buildJsonObject {
        put("type", "event")
        put("data", LabJson.encodeToJsonElement(ev))
    }.toString()

    fun accept(sessionId: String) = obj("session.accept", "session_id" to sessionId)
    fun deny(sessionId: String, reason: String) = obj("session.deny", "session_id" to sessionId, "reason" to reason.take(120))
    fun start(type: SessionType, clientRef: String) = obj("session.start", "session_type" to type.wire, "client_ref" to clientRef)
    fun stop(sessionId: String, reason: String) = obj("session.stop", "session_id" to sessionId, "reason" to reason.take(120))
    fun offer(sessionId: String, sdp: String) = obj("webrtc.offer", "session_id" to sessionId, "sdp" to sdp)
    fun ping() = obj("ping")

    fun ice(sessionId: String, candidate: String, sdpMid: String?, sdpMLineIndex: Int): String = buildJsonObject {
        put("type", "webrtc.ice")
        put("session_id", sessionId)
        put("candidate", buildJsonObject {
            put("candidate", candidate)
            put("sdpMid", sdpMid)
            put("sdpMLineIndex", sdpMLineIndex)
        })
    }.toString()

    fun commandResult(commandId: String, ok: Boolean, result: Map<String, JsonElement>): String = buildJsonObject {
        put("type", "command.result")
        put("command_id", commandId)
        put("ok", ok)
        put("result", JsonObject(result))
    }.toString()

    fun location(sessionId: String, lat: Double, lon: Double, accuracy: Float?): String = buildJsonObject {
        put("type", "location")
        put("session_id", sessionId)
        put("latitude", lat)
        put("longitude", lon)
        if (accuracy != null) put("accuracy_m", accuracy.toDouble())
    }.toString()

    private fun obj(type: String, vararg pairs: Pair<String, String>): String = buildJsonObject {
        put("type", type)
        pairs.forEach { (k, v) -> put(k, v) }
    }.toString()

    @Suppress("unused")
    private fun JsonElement.bool(): Boolean? = (this as? JsonPrimitive)?.booleanOrNull
    @Suppress("unused")
    private fun JsonElement.text(): String? = this.jsonPrimitive.contentOrNull
}
