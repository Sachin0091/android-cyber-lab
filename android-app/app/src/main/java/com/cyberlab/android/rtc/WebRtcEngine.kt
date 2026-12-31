package com.cyberlab.android.rtc

import android.content.Context
import android.content.Intent
import android.media.projection.MediaProjection
import android.util.Log
import androidx.lifecycle.LifecycleOwner
import com.cyberlab.android.core.IceServerDto
import org.webrtc.AudioSource
import org.webrtc.AudioTrack
import org.webrtc.DataChannel
import org.webrtc.DefaultVideoDecoderFactory
import org.webrtc.DefaultVideoEncoderFactory
import org.webrtc.EglBase
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.MediaStreamTrack
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RtpReceiver
import org.webrtc.RtpTransceiver
import org.webrtc.ScreenCapturerAndroid
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import org.webrtc.SurfaceTextureHelper
import org.webrtc.VideoCapturer
import org.webrtc.VideoSource
import org.webrtc.VideoTrack
import org.webrtc.audio.JavaAudioDeviceModule
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlin.coroutines.suspendCoroutine

/** An active capture (one per approved session) whose track can be attached to peer connections. */
class CaptureHandle(
    val track: MediaStreamTrack,
    private val capturer: VideoCapturer?,
    private val videoSource: VideoSource?,
    private val audioSource: AudioSource?,
    private val helper: SurfaceTextureHelper?,
) {
    fun dispose() {
        try {
            capturer?.stopCapture()
        } catch (e: Exception) {
            Log.w("CaptureHandle", "stopCapture: ${e.message}")
        }
        capturer?.dispose()
        track.dispose()
        videoSource?.dispose()
        audioSource?.dispose()
        helper?.dispose()
    }
}

/**
 * Owns the PeerConnectionFactory. Media is sent over DTLS-SRTP peer-to-peer
 * (or relayed by TURN) - never through the WebSocket.
 */
class WebRtcEngine(private val context: Context) {
    val egl: EglBase by lazy { EglBase.create() }

    private val factory: PeerConnectionFactory by lazy {
        PeerConnectionFactory.initialize(PeerConnectionFactory.InitializationOptions.builder(context).createInitializationOptions())
        PeerConnectionFactory.builder()
            .setVideoEncoderFactory(DefaultVideoEncoderFactory(egl.eglBaseContext, true, true))
            .setVideoDecoderFactory(DefaultVideoDecoderFactory(egl.eglBaseContext))
            .setAudioDeviceModule(JavaAudioDeviceModule.builder(context).createAudioDeviceModule())
            .createPeerConnectionFactory()
    }

    fun startScreenCapture(projectionData: Intent, width: Int, height: Int, onStopped: () -> Unit): CaptureHandle {
        val capturer = ScreenCapturerAndroid(projectionData, object : MediaProjection.Callback() {
            override fun onStop() {
                Log.i(TAG, "MediaProjection stopped by system/user")
                onStopped()
            }
        })
        return startVideo(capturer, isScreencast = true, width, height, 15, "screen")
    }

    fun startCameraCapture(owner: LifecycleOwner): CaptureHandle =
        startVideo(CameraXCapturer(owner), isScreencast = false, 640, 480, 15, "camera")

    private fun startVideo(capturer: VideoCapturer, isScreencast: Boolean, w: Int, h: Int, fps: Int, label: String): CaptureHandle {
        val helper = SurfaceTextureHelper.create("capture-$label", egl.eglBaseContext)
        val source = factory.createVideoSource(isScreencast)
        capturer.initialize(helper, context, source.capturerObserver)
        capturer.startCapture(w, h, fps)
        val track: VideoTrack = factory.createVideoTrack("lab-$label", source)
        track.setEnabled(true)
        return CaptureHandle(track, capturer, source, null, helper)
    }

    fun startMicrophone(): CaptureHandle {
        val constraints = MediaConstraints().apply {
            mandatory.add(MediaConstraints.KeyValuePair("googEchoCancellation", "true"))
            mandatory.add(MediaConstraints.KeyValuePair("googNoiseSuppression", "true"))
        }
        val source = factory.createAudioSource(constraints)
        val track: AudioTrack = factory.createAudioTrack("lab-microphone", source)
        track.setEnabled(true)
        return CaptureHandle(track, null, null, source, null)
    }

    interface PeerEvents {
        fun onIceCandidate(candidate: IceCandidate)
        fun onConnectionState(state: PeerConnection.PeerConnectionState)
    }

    fun createPeer(ice: List<IceServerDto>, events: PeerEvents): PeerConnection {
        val servers = ice.map { s ->
            PeerConnection.IceServer.builder(s.urls).apply {
                s.username?.let { setUsername(it) }
                s.credential?.let { setPassword(it) }
            }.createIceServer()
        }
        val config = PeerConnection.RTCConfiguration(servers).apply {
            sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
            continualGatheringPolicy = PeerConnection.ContinualGatheringPolicy.GATHER_CONTINUALLY
            bundlePolicy = PeerConnection.BundlePolicy.MAXBUNDLE
            rtcpMuxPolicy = PeerConnection.RtcpMuxPolicy.REQUIRE
        }
        val observer = object : PeerConnection.Observer {
            override fun onSignalingChange(state: PeerConnection.SignalingState) {}
            override fun onIceConnectionChange(state: PeerConnection.IceConnectionState) {}
            override fun onIceConnectionReceivingChange(receiving: Boolean) {}
            override fun onIceGatheringChange(state: PeerConnection.IceGatheringState) {}
            override fun onIceCandidate(candidate: IceCandidate) = events.onIceCandidate(candidate)
            override fun onIceCandidatesRemoved(candidates: Array<out IceCandidate>) {}
            override fun onAddStream(stream: MediaStream) {}
            override fun onRemoveStream(stream: MediaStream) {}
            override fun onDataChannel(channel: DataChannel) {}
            override fun onRenegotiationNeeded() {}
            override fun onAddTrack(receiver: RtpReceiver, streams: Array<out MediaStream>) {}
            override fun onConnectionChange(newState: PeerConnection.PeerConnectionState) = events.onConnectionState(newState)
        }
        return factory.createPeerConnection(config, observer) ?: error("createPeerConnection failed")
    }

    /** Adds the capture track send-only and returns the local offer SDP. */
    suspend fun createOffer(pc: PeerConnection, handle: CaptureHandle): String {
        pc.addTransceiver(handle.track, RtpTransceiver.RtpTransceiverInit(RtpTransceiver.RtpTransceiverDirection.SEND_ONLY, listOf("lab")))
        val offer = suspendCoroutine<SessionDescription> { cont ->
            pc.createOffer(object : SimpleSdp() {
                override fun onCreateSuccess(sdp: SessionDescription) = cont.resume(sdp)
                override fun onCreateFailure(error: String) = cont.resumeWithException(IllegalStateException(error))
            }, MediaConstraints())
        }
        setLocal(pc, offer)
        return offer.description
    }

    private suspend fun setLocal(pc: PeerConnection, sdp: SessionDescription) = suspendCoroutine<Unit> { cont ->
        pc.setLocalDescription(object : SimpleSdp() {
            override fun onSetSuccess() = cont.resume(Unit)
            override fun onSetFailure(error: String) = cont.resumeWithException(IllegalStateException(error))
        }, sdp)
    }

    suspend fun setAnswer(pc: PeerConnection, sdp: String) = suspendCoroutine<Unit> { cont ->
        pc.setRemoteDescription(object : SimpleSdp() {
            override fun onSetSuccess() = cont.resume(Unit)
            override fun onSetFailure(error: String) = cont.resumeWithException(IllegalStateException(error))
        }, SessionDescription(SessionDescription.Type.ANSWER, sdp))
    }

    private abstract class SimpleSdp : SdpObserver {
        override fun onCreateSuccess(sdp: SessionDescription) {}
        override fun onSetSuccess() {}
        override fun onCreateFailure(error: String) {}
        override fun onSetFailure(error: String) {}
    }

    companion object {
        private const val TAG = "WebRtcEngine"
    }
}
