package com.cyberlab.android.session

import android.content.Intent
import android.util.Log
import androidx.core.content.ContextCompat
import com.cyberlab.android.Lab
import com.cyberlab.android.core.ConsentRequest
import com.cyberlab.android.core.LabSession
import com.cyberlab.android.core.Protocol
import com.cyberlab.android.core.SessionType
import com.cyberlab.android.notifications.Notifications
import com.cyberlab.android.rtc.CaptureHandle
import com.cyberlab.android.rtc.WebRtcEngine
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.webrtc.IceCandidate
import org.webrtc.PeerConnection
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap

data class ActiveSession(
    val id: String,
    val type: SessionType,
    val startedAt: Long,
    val initiatedBy: String,
    val stream: String = "waiting for viewer",
)

/**
 * Session lifecycle on the phone:
 *   consent (in-app dialog [+ Android MediaProjection dialog])  ->  foreground service starts capture
 *   -> session.accept  -> viewer joins -> WebRTC offer/answer/ICE  -> stop (either side / expiry)
 */
class SessionController(private val lab: Lab) {
    private val _active = MutableStateFlow<Map<String, ActiveSession>>(emptyMap())
    val active: StateFlow<Map<String, ActiveSession>> = _active

    private val pendingStarts = ConcurrentHashMap<String, Pair<SessionType, Intent?>>()
    private val captures = ConcurrentHashMap<String, CaptureHandle>()
    private val peers = ConcurrentHashMap<String, PeerConnection>()
    private val pendingIce = ConcurrentHashMap<String, MutableList<IceCandidate>>()
    private val initiatedBy = ConcurrentHashMap<String, String>()

    fun isActive(id: String) = _active.value.containsKey(id)

    // ------------------------------------------------------------------ consent
    /** User tapped Allow (and, for screen, approved the system dialog -> [projectionData]). */
    fun approve(req: ConsentRequest, projectionData: Intent?) {
        lab.removeConsent(req.sessionId)
        Notifications.cancelConsent(lab.app, req.sessionId)
        initiatedBy[req.sessionId] = req.requestedBy
        lab.log("You approved ${req.type.label} for ${req.requestedBy}")
        startService(req.sessionId, req.type, projectionData)
    }

    fun deny(req: ConsentRequest, reason: String) {
        lab.removeConsent(req.sessionId)
        Notifications.cancelConsent(lab.app, req.sessionId)
        lab.send(Protocol.deny(req.sessionId, reason))
        lab.log("You denied ${req.type.label} for ${req.requestedBy}")
    }

    /** The phone user starts a session from the app UI (consent is the tap itself + OS prompts). */
    fun startOwn(type: SessionType, projectionData: Intent?): Boolean {
        val ref = UUID.randomUUID().toString().take(8)
        pendingStarts[ref] = type to projectionData
        val sent = lab.send(Protocol.start(type, ref))
        if (!sent) {
            pendingStarts.remove(ref)
            lab.toast("Not connected to the lab server")
        }
        return sent
    }

    fun onSessionCreated(clientRef: String, session: LabSession) {
        val (type, data) = pendingStarts.remove(clientRef) ?: return
        initiatedBy[session.id] = "you (on this phone)"
        startService(session.id, type, data)
    }

    fun onSessionError(clientRef: String?, sessionId: String?, error: String) {
        clientRef?.let { pendingStarts.remove(it) }
        lab.log("Session error: $error")
    }

    private fun startService(sessionId: String, type: SessionType, projectionData: Intent?) {
        val intent = Intent(lab.app, LabSessionService::class.java).apply {
            action = LabSessionService.ACTION_START
            putExtra(LabSessionService.EXTRA_SESSION_ID, sessionId)
            putExtra(LabSessionService.EXTRA_TYPE, type.wire)
            projectionData?.let { putExtra(LabSessionService.EXTRA_PROJECTION, it) }
        }
        ContextCompat.startForegroundService(lab.app, intent)
    }

    // ------------------------------------------------------------------ called by the service
    fun onCaptureReady(sessionId: String, type: SessionType, handle: CaptureHandle?) {
        handle?.let { captures[sessionId] = it }
        _active.update { it + (sessionId to ActiveSession(sessionId, type, System.currentTimeMillis(), initiatedBy[sessionId] ?: "lab")) }
        lab.send(Protocol.accept(sessionId))
        lab.log("${type.label} session started - visible notification shown")
    }

    fun onCaptureFailed(sessionId: String, type: SessionType, reason: String) {
        lab.send(Protocol.deny(sessionId, "capture failed: $reason"))
        lab.log("${type.label} could not start: $reason")
    }

    // ------------------------------------------------------------------ stop
    /** Stop requested on the phone (UI or notification). */
    fun stop(sessionId: String, reason: String = "stopped on device") {
        lab.send(Protocol.stop(sessionId, reason))
        stopLocal(sessionId, reason)
    }

    /** Tear down local capture (server already knows, or we just told it). */
    fun stopLocal(sessionId: String, reason: String) {
        closePeer(sessionId)
        captures.remove(sessionId)?.dispose()
        val removed = _active.value[sessionId]
        _active.update { it - sessionId }
        if (LabSessionService.isRunning) {
            try {
                lab.app.startService(Intent(lab.app, LabSessionService::class.java).apply {
                    action = LabSessionService.ACTION_REMOVE
                    putExtra(LabSessionService.EXTRA_SESSION_ID, sessionId)
                })
            } catch (e: IllegalStateException) {
                Log.w(TAG, "service not reachable: ${e.message}")
            }
        }
        if (removed != null) lab.log("${removed.type.label} session ended: $reason")
    }

    fun stopAll(reason: String) {
        _active.value.keys.toList().forEach { stop(it, reason) }
    }

    // ------------------------------------------------------------------ WebRTC
    fun onViewerJoined(sessionId: String) {
        val session = _active.value[sessionId] ?: return
        val handle = captures[sessionId] ?: return // location sessions have no media
        closePeer(sessionId)
        lab.scope.launch {
            try {
                val ice = lab.api.iceServers().iceServers
                val pc = lab.rtc.createPeer(ice, object : WebRtcEngine.PeerEvents {
                    override fun onIceCandidate(candidate: IceCandidate) {
                        lab.send(Protocol.ice(sessionId, candidate.sdp, candidate.sdpMid, candidate.sdpMLineIndex))
                    }

                    override fun onConnectionState(state: PeerConnection.PeerConnectionState) {
                        setStream(sessionId, state.name.lowercase())
                        when (state) {
                            PeerConnection.PeerConnectionState.CONNECTED ->
                                lab.report("webrtc.connected", "${session.type.wire} stream connected", sessionId)
                            PeerConnection.PeerConnectionState.FAILED ->
                                lab.report("webrtc.failed", "${session.type.wire} stream failed (viewer will retry)", sessionId)
                            else -> Unit
                        }
                    }
                })
                peers[sessionId] = pc
                val sdp = lab.rtc.createOffer(pc, handle)
                lab.send(Protocol.offer(sessionId, sdp))
                setStream(sessionId, "negotiating")
            } catch (e: Exception) {
                Log.e(TAG, "offer failed", e)
                setStream(sessionId, "error: ${e.message}")
            }
        }
    }

    fun onAnswer(sessionId: String, sdp: String) {
        val pc = peers[sessionId] ?: return
        lab.scope.launch {
            try {
                lab.rtc.setAnswer(pc, sdp)
                pendingIce.remove(sessionId)?.forEach { pc.addIceCandidate(it) }
            } catch (e: Exception) {
                Log.e(TAG, "setAnswer failed", e)
            }
        }
    }

    fun onRemoteIce(sessionId: String, candidate: String, sdpMid: String?, index: Int) {
        if (candidate.isBlank()) return
        val c = IceCandidate(sdpMid, index, candidate)
        val pc = peers[sessionId]
        if (pc == null || pc.remoteDescription == null) {
            pendingIce.getOrPut(sessionId) { mutableListOf() }.add(c)
        } else {
            pc.addIceCandidate(c)
        }
    }

    fun closePeer(sessionId: String) {
        peers.remove(sessionId)?.let {
            try {
                it.dispose()
            } catch (e: Exception) {
                Log.w(TAG, "peer dispose: ${e.message}")
            }
        }
        pendingIce.remove(sessionId)
        setStream(sessionId, "waiting for viewer")
    }

    private fun setStream(id: String, text: String) {
        _active.update { m -> m[id]?.let { m + (id to it.copy(stream = text)) } ?: m }
    }

    companion object {
        private const val TAG = "SessionController"
    }
}
