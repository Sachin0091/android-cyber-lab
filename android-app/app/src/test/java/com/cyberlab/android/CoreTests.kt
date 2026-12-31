package com.cyberlab.android

import com.cyberlab.android.core.Backoff
import com.cyberlab.android.core.Format
import com.cyberlab.android.core.Heartbeat
import com.cyberlab.android.core.Inbound
import com.cyberlab.android.core.LabIdentity
import com.cyberlab.android.core.LabJson
import com.cyberlab.android.core.Protocol
import com.cyberlab.android.core.ServerUrl
import com.cyberlab.android.core.SessionType
import com.cyberlab.android.device.DeviceSnapshot
import com.cyberlab.android.device.Diagnostics
import com.cyberlab.android.device.PermissionMonitor
import com.cyberlab.android.rtc.I420
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer
import kotlin.random.Random

class ProtocolTest {
    @Test fun parsesSessionRequest() {
        val m = Protocol.parse(
            """{"type":"session.request","session_id":"11111111-1111-1111-1111-111111111111","session_type":"camera",
               "requested_by":"analyst1","consent_deadline":"2030-01-01T00:00:00+00:00"}""",
        )
        m as Inbound.SessionRequest
        assertEquals(SessionType.CAMERA, m.type)
        assertEquals("analyst1", m.requestedBy)
        assertEquals(1893456000000L, m.deadlineMs)
    }

    @Test fun parsesSignaling() {
        val ice = Protocol.parse("""{"type":"webrtc.ice","session_id":"s","candidate":{"candidate":"candidate:1 1 udp 1 1.2.3.4 5 typ host","sdpMid":"0","sdpMLineIndex":0}}""")
        assertEquals(Inbound.Ice("s", "candidate:1 1 udp 1 1.2.3.4 5 typ host", "0", 0), ice)
        assertEquals(Inbound.Answer("s", "v=0"), Protocol.parse("""{"type":"webrtc.answer","session_id":"s","sdp":"v=0"}"""))
        assertEquals(Inbound.ViewerJoined("s"), Protocol.parse("""{"type":"webrtc.viewer_joined","session_id":"s"}"""))
    }

    @Test fun parsesSessionActiveWithExtraFields() {
        val m = Protocol.parse(
            """{"type":"session.active","session":{"id":"a","device_id":"d","session_type":"screen","status":"active",
              "initiated_by":"dashboard","requested_by":"admin","created_at":"2026-01-01T00:00:00","expires_at":"2026-01-01T00:30:00",
              "new_server_field":123}}""",
        )
        m as Inbound.SessionActive
        assertEquals(SessionType.SCREEN, m.session.type)
    }

    @Test fun malformedAndUnknownMessagesAreSafe() {
        assertTrue(Protocol.parse("not json") is Inbound.Error)
        assertTrue(Protocol.parse("""{"type":"session.request"}""") !is Inbound.SessionRequest)
        assertTrue(Protocol.parse("""{"type":"session.request","session_type":"camera"}""") is Inbound.Error)
        assertEquals(Inbound.Unknown("shell.exec"), Protocol.parse("""{"type":"shell.exec","cmd":"id"}"""))
        assertEquals(Inbound.Unknown("session.request"), Protocol.parse("""{"type":"session.request","session_id":"x","session_type":"keylogger"}"""))
        assertEquals(Inbound.DeviceRevoked, Protocol.parse("""{"type":"device.revoked"}"""))
    }

    @Test fun buildsOutboundMessages() {
        val hb = LabJson.parseToJsonElement(Protocol.heartbeat(Heartbeat(batteryLevel = 50, permissions = mapOf("camera" to "granted")))).jsonObject
        assertEquals("heartbeat", hb["type"]!!.jsonPrimitive.content)
        assertEquals(50, hb["data"]!!.jsonObject["battery_level"]!!.jsonPrimitive.content.toInt())
        val ice = LabJson.parseToJsonElement(Protocol.ice("s", "candidate:x", "0", 1)).jsonObject
        assertEquals(1, ice["candidate"]!!.jsonObject["sdpMLineIndex"]!!.jsonPrimitive.content.toInt())
        val deny = LabJson.parseToJsonElement(Protocol.deny("s", "x".repeat(500))).jsonObject
        assertEquals(120, deny["reason"]!!.jsonPrimitive.content.length) // matches server max_length
        val loc = LabJson.parseToJsonElement(Protocol.location("s", 1.5, -2.5, 10f)).jsonObject
        assertEquals("location", loc["type"]!!.jsonPrimitive.content)
    }
}

class UtilTest {
    @Test fun backoffGrowsWithJitterAndCaps() {
        val b = Backoff(1000, 30_000, Random(1))
        val delays = (0 until 12).map { b.nextDelayMs() }
        assertTrue(delays.all { it in 500..30_000 })
        assertTrue(delays[0] <= 1000)
        assertTrue(delays.last() >= 15_000) // capped region: half fixed + jitter
        b.reset()
        assertTrue(b.nextDelayMs() <= 1000)
    }

    @Test fun serverUrlNormalisation() {
        assertEquals(ServerUrl.Result.Ok("https://192.168.1.20:8443"), ServerUrl.normalize(" 192.168.1.20:8443/ ", false))
        assertEquals(ServerUrl.Result.Ok("https://lab.example.edu"), ServerUrl.normalize("https://lab.example.edu", false))
        assertTrue(ServerUrl.normalize("http://10.0.2.2:8000", false) is ServerUrl.Result.Invalid)
        assertEquals(ServerUrl.Result.Ok("http://10.0.2.2:8000"), ServerUrl.normalize("http://10.0.2.2:8000", true))
        assertTrue(ServerUrl.normalize("https://evil.example/phish?x=1", false) is ServerUrl.Result.Invalid)
        assertTrue(ServerUrl.normalize("https://user:pw@host", false) is ServerUrl.Result.Invalid)
        assertTrue(ServerUrl.normalize("ftp://host", false) is ServerUrl.Result.Invalid)
        assertTrue(ServerUrl.normalize("", false) is ServerUrl.Result.Invalid)
        assertEquals("wss://h:1", ServerUrl.toWebSocket("https://h:1"))
        assertEquals("ws://10.0.2.2:8000", ServerUrl.toWebSocket("http://10.0.2.2:8000"))
    }

    @Test fun labIdentifierFormat() {
        val ids = (1..200).map { LabIdentity.generate() }
        assertTrue(ids.all { LabIdentity.isValid(it) })
        assertTrue(ids.toSet().size == ids.size)
        assertFalse(LabIdentity.isValid("LAB-../../x"))
    }

    @Test fun formatBytes() {
        assertEquals("0 B", Format.bytes(0))
        assertEquals("1.5 KB", Format.bytes(1536))
        assertEquals("10 GB", Format.bytes(10L * 1024 * 1024 * 1024))
        assertEquals("—", Format.bytes(null))
    }

    @Test fun permissionDiff() {
        val d = PermissionMonitor.diff(mapOf("camera" to "not_requested", "microphone" to "granted"), mapOf("camera" to "granted", "microphone" to "granted", "location_fine" to "denied"))
        assertEquals(listOf(Triple("camera", "not_requested", "granted"), Triple("location_fine", null, "denied")), d)
    }
}

class DiagnosticsTest {
    private val snap = DeviceSnapshot("Google", "Pixel 8", "15", 35, "2026-10-05", "1.0.0", 77, true, "wifi", true, false, 10, 100)

    @Test fun onlyPredefinedActions() {
        assertEquals(6, Diagnostics.ACTIONS.size)
        val (ok, res) = Diagnostics.run("get_battery_status", snap, emptyList(), true)
        assertTrue(ok)
        assertEquals(JsonPrimitive(77), res["level"])
        val (bad, err) = Diagnostics.run("exec_shell", snap, emptyList(), true)
        assertFalse(bad)
        assertEquals(JsonPrimitive("unsupported action"), err["error"])
    }

    @Test fun everyActionProducesResult() {
        Diagnostics.ACTIONS.forEach { assertTrue(it, Diagnostics.run(it, snap, listOf("camera"), false).first) }
    }
}

class I420Test {
    private fun plane(w: Int, h: Int, stride: Int, f: (Int, Int) -> Int): ByteBuffer {
        val b = ByteBuffer.allocateDirect(stride * h)
        for (y in 0 until h) for (x in 0 until w) b.put(y * stride + x, f(x, y).toByte())
        return b
    }

    @Test fun copiesPaddedPlanarImage() {
        val w = 6; val h = 4
        val y = plane(w, h, 8) { x, r -> r * 10 + x }
        val u = plane(3, 2, 4) { x, r -> 100 + r * 10 + x }
        val v = plane(3, 2, 4) { x, r -> 200 + r * 10 + x }
        val dy = ByteBuffer.allocateDirect(w * h); val du = ByteBuffer.allocateDirect(6); val dv = ByteBuffer.allocateDirect(6)
        I420.copy(w, h, y, 8, u, v, 4, 1, dy, w, du, 3, dv, 3)
        assertEquals(23, dy.get(2 * w + 3).toInt())
        assertEquals(111, du.get(1 * 3 + 1).toInt() and 0xff)
        assertEquals(212, dv.get(1 * 3 + 2).toInt() and 0xff)
    }

    @Test fun copiesSemiPlanarChroma() {
        val w = 4; val h = 2
        val y = plane(w, h, w) { x, r -> x + r }
        // interleaved UV with pixel stride 2 (NV12 style): U at even, V at odd offsets
        val uv = ByteBuffer.allocateDirect(8)
        listOf(1, 2, 3, 4).forEachIndexed { i, b -> uv.put(i, b.toByte()) }
        val u = uv.duplicate(); val v = (uv.duplicate().position(1) as ByteBuffer).slice()
        val dy = ByteBuffer.allocateDirect(8); val du = ByteBuffer.allocateDirect(2); val dv = ByteBuffer.allocateDirect(2)
        I420.copy(w, h, y, w, u, v, 4, 2, dy, w, du, 2, dv, 2)
        assertEquals(listOf(1, 3), listOf(du.get(0).toInt(), du.get(1).toInt()))
        assertEquals(listOf(2, 4), listOf(dv.get(0).toInt(), dv.get(1).toInt()))
    }
}
