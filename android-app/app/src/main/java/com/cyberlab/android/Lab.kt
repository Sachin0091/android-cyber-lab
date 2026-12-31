package com.cyberlab.android

import android.annotation.SuppressLint
import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.os.Build
import android.util.Log
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import com.cyberlab.android.core.ConsentRequest
import com.cyberlab.android.core.DeviceEvent
import com.cyberlab.android.core.Heartbeat
import com.cyberlab.android.core.Inbound
import com.cyberlab.android.core.LabIdentity
import com.cyberlab.android.core.LabSession
import com.cyberlab.android.core.Protocol
import com.cyberlab.android.core.RegisterRequest
import com.cyberlab.android.core.ServerUrl
import com.cyberlab.android.data.SecureStore
import com.cyberlab.android.device.DeviceInfoCollector
import com.cyberlab.android.device.DeviceSnapshot
import com.cyberlab.android.device.Diagnostics
import com.cyberlab.android.device.PermissionMonitor
import com.cyberlab.android.media.MediaRepository
import com.cyberlab.android.net.ApiClient
import com.cyberlab.android.net.ApiException
import com.cyberlab.android.net.CredentialProvider
import com.cyberlab.android.net.LabSocket
import com.cyberlab.android.net.LinkState
import com.cyberlab.android.notifications.Notifications
import com.cyberlab.android.rtc.WebRtcEngine
import com.cyberlab.android.session.SessionController
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

data class ActivityLogEntry(val time: Long, val text: String)

/**
 * Process-wide lab state + orchestration (a tiny service locator; no DI framework needed).
 * Everything the phone shares is either user-initiated or approved by the user on-screen.
 */
@SuppressLint("StaticFieldLeak")
object Lab {
    lateinit var app: Context
        private set
    lateinit var store: SecureStore
        private set
    lateinit var api: ApiClient
        private set
    lateinit var socket: LabSocket
        private set
    lateinit var deviceInfo: DeviceInfoCollector
        private set
    lateinit var permissions: PermissionMonitor
        private set
    lateinit var rtc: WebRtcEngine
        private set
    lateinit var sessions: SessionController
        private set
    lateinit var media: MediaRepository
        private set

    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    private val _enrolled = MutableStateFlow(false)
    val enrolled: StateFlow<Boolean> = _enrolled
    val link: StateFlow<LinkState> get() = socket.state
    private val _snapshot = MutableStateFlow<DeviceSnapshot?>(null)
    val snapshot: StateFlow<DeviceSnapshot?> = _snapshot
    private val _perms = MutableStateFlow<Map<String, String>>(emptyMap())
    val permissionStates: StateFlow<Map<String, String>> = _perms
    private val _lastHeartbeat = MutableStateFlow<Long?>(null)
    val lastHeartbeat: StateFlow<Long?> = _lastHeartbeat
    private val _consent = MutableStateFlow<List<ConsentRequest>>(emptyList())
    val consentQueue: StateFlow<List<ConsentRequest>> = _consent
    private val _history = MutableStateFlow<List<LabSession>>(emptyList())
    val history: StateFlow<List<LabSession>> = _history
    private val _log = MutableStateFlow<List<ActivityLogEntry>>(emptyList())
    val activityLog: StateFlow<List<ActivityLogEntry>> = _log
    private val _message = MutableStateFlow<String?>(null)
    val userMessage: StateFlow<String?> = _message

    @Volatile var foreground = false
        private set
    private var heartbeatJob: Job? = null
    private var inboundJob: Job? = null

    private val creds = object : CredentialProvider {
        override val baseUrl get() = store.get(SecureStore.SERVER_URL)
        override val deviceId get() = store.get(SecureStore.DEVICE_ID)
        override val deviceSecret get() = store.get(SecureStore.DEVICE_SECRET)
        @Volatile override var accessToken: String? = null
    }

    val serverUrl: String? get() = creds.baseUrl
    val labIdentifier: String? get() = store.get(SecureStore.LAB_ID)

    fun init(context: Context) {
        app = context.applicationContext
        store = SecureStore(app)
        api = ApiClient(creds)
        socket = LabSocket(api, creds, scope)
        deviceInfo = DeviceInfoCollector(app)
        permissions = PermissionMonitor(app)
        rtc = WebRtcEngine(app)
        sessions = SessionController(this)
        media = MediaRepository(app, this)
        Notifications.createChannels(app)
        _enrolled.value = creds.deviceId != null && creds.deviceSecret != null && creds.baseUrl != null
        refreshLocalState()

        ProcessLifecycleOwner.get().lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onStart(owner: LifecycleOwner) {
                foreground = true
                refreshLocalState()
                if (_enrolled.value) {
                    connect()
                    socket.kick()
                    report("app.foreground", "Lab app opened")
                }
            }

            override fun onStop(owner: LifecycleOwner) {
                foreground = false
                if (_enrolled.value) report("app.background", "Lab app moved to background")
            }
        })
        app.getSystemService(ConnectivityManager::class.java)?.registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                if (_enrolled.value) socket.kick()
            }
        })
    }

    fun log(text: String) {
        _log.update { (listOf(ActivityLogEntry(System.currentTimeMillis(), text)) + it).take(100) }
        Log.i("Lab", text)
    }

    fun toast(text: String?) {
        _message.value = text
    }

    fun refreshLocalState() {
        _snapshot.value = deviceInfo.snapshot()
        _perms.value = permissions.states()
    }

    // ------------------------------------------------------------------ enrollment
    suspend fun enroll(serverInput: String, enrollmentCode: String, displayName: String): Result<Unit> = runCatching {
        val url = when (val r = ServerUrl.normalize(serverInput, BuildConfig.ALLOW_CLEARTEXT)) {
            is ServerUrl.Result.Ok -> r.baseUrl
            is ServerUrl.Result.Invalid -> throw IllegalArgumentException(r.reason)
        }
        store.put(SecureStore.SERVER_URL, url)
        val s = deviceInfo.snapshot()
        val labId = LabIdentity.generate()
        val resp = try {
            api.register(
                RegisterRequest(
                    enrollmentToken = enrollmentCode.trim(),
                    labIdentifier = labId,
                    displayName = displayName.ifBlank { "${s.manufacturer} ${s.model}" }.take(120),
                    manufacturer = s.manufacturer,
                    model = s.model,
                    androidVersion = s.androidVersion,
                    sdkInt = s.sdkInt,
                    appVersion = s.appVersion,
                ),
            )
        } catch (e: Exception) {
            store.put(SecureStore.SERVER_URL, null)
            throw e
        }
        store.put(SecureStore.DEVICE_ID, resp.deviceId)
        store.put(SecureStore.DEVICE_SECRET, resp.deviceSecret)
        store.put(SecureStore.LAB_ID, labId)
        creds.accessToken = resp.accessToken
        _enrolled.value = true
        log("Enrolled as $labId with $url")
        connect()
        report("app.started", "Lab app enrolled and connected")
    }

    fun unenroll() {
        sessions.stopAll("device unenrolled")
        disconnect()
        store.clear()
        creds.accessToken = null
        _enrolled.value = false
        _history.value = emptyList()
        log("Unenrolled - all lab credentials removed from this phone")
    }

    // ------------------------------------------------------------------ connection
    fun connect() {
        if (!_enrolled.value) return
        socket.start()
        if (inboundJob?.isActive != true) {
            inboundJob = scope.launch { socket.inbound.collect { handle(it) } }
        }
        if (heartbeatJob?.isActive != true) {
            heartbeatJob = scope.launch {
                while (isActive) {
                    sendHeartbeat()
                    delay(if (socket.state.value == LinkState.CONNECTED) 20_000 else 30_000)
                }
            }
        }
    }

    fun disconnect() {
        heartbeatJob?.cancel()
        inboundJob?.cancel()
        socket.stop()
    }

    private fun heartbeatBody(): Heartbeat {
        refreshLocalState()
        val s = _snapshot.value!!
        return Heartbeat(
            batteryLevel = s.batteryLevel,
            charging = s.charging,
            networkType = s.networkType,
            storageFreeBytes = s.storageFree,
            storageTotalBytes = s.storageTotal,
            appVersion = s.appVersion,
            permissions = _perms.value,
            extra = mapOf(
                "app_state" to if (foreground) "foreground" else "background",
                "active_sessions" to sessions.active.value.keys.size.toString(),
                "security_patch" to s.securityPatch,
            ),
        )
    }

    suspend fun sendHeartbeat() {
        try {
            if (socket.state.value == LinkState.CONNECTED) {
                socket.send(Protocol.heartbeat(heartbeatBody()))
            } else {
                api.heartbeat(heartbeatBody())
            }
            _lastHeartbeat.value = System.currentTimeMillis()
        } catch (e: ApiException) {
            if (e.code == 403) onRevoked()
            Log.w("Lab", "heartbeat failed: ${e.message}")
        } catch (e: Exception) {
            Log.w("Lab", "heartbeat failed: ${e.message}")
        }
    }

    /** Report a device-side event (allow-listed types only; the server assigns severity). */
    fun report(type: String, description: String, sessionId: String? = null, data: Map<String, String> = emptyMap()) {
        val ev = DeviceEvent(type, description.take(500), sessionId, JsonObject(data.mapValues { JsonPrimitive(it.value) }))
        scope.launch {
            if (!socket.send(Protocol.event(ev))) {
                try {
                    api.event(ev)
                } catch (e: Exception) {
                    Log.w("Lab", "event not delivered: ${e.message}")
                }
            }
        }
    }

    fun send(text: String): Boolean = socket.send(text)

    // ------------------------------------------------------------------ inbound protocol
    private suspend fun handle(msg: Inbound) {
        when (msg) {
            is Inbound.Hello -> {
                log("Connected to lab server")
                // Sessions the server thinks are active but this process no longer captures (app restart) are closed.
                msg.sessions.filter { it.status == "active" && !sessions.isActive(it.id) }.forEach {
                    socket.send(Protocol.stop(it.id, "app restarted - capture no longer running"))
                }
                sendHeartbeat()
                refreshHistory()
                media.refreshOffers()
            }
            is Inbound.SessionRequest -> {
                if (_consent.value.none { it.sessionId == msg.sessionId }) {
                    _consent.update { it + ConsentRequest(msg.sessionId, msg.type, msg.requestedBy, msg.deadlineMs) }
                    log("${msg.requestedBy} requests ${msg.type.label} - waiting for your decision")
                    Notifications.consentRequest(app, msg.sessionId, msg.type, msg.requestedBy)
                    report("session.consent_shown", "Consent prompt shown for ${msg.type.wire}", msg.sessionId)
                }
            }
            is Inbound.SessionCreated -> sessions.onSessionCreated(msg.clientRef, msg.session)
            is Inbound.SessionActive -> {
                log("${msg.session.type?.label ?: msg.session.sessionType} session is active")
                refreshHistory()
            }
            is Inbound.SessionError -> {
                sessions.onSessionError(msg.clientRef, msg.sessionId, msg.error)
                toast("Session error: ${msg.error}")
            }
            is Inbound.SessionStop -> {
                removeConsent(msg.sessionId)
                Notifications.cancelConsent(app, msg.sessionId)
                sessions.stopLocal(msg.sessionId, msg.reason)
                refreshHistory()
            }
            is Inbound.ViewerJoined -> sessions.onViewerJoined(msg.sessionId)
            is Inbound.ViewerLeft -> sessions.closePeer(msg.sessionId)
            is Inbound.Answer -> sessions.onAnswer(msg.sessionId, msg.sdp)
            is Inbound.Ice -> sessions.onRemoteIce(msg.sessionId, msg.candidate, msg.sdpMid, msg.sdpMLineIndex)
            is Inbound.Command -> runCommand(msg)
            is Inbound.FileOffer -> {
                log("Lab offered a file: ${msg.media.originalName}")
                Notifications.fileOffered(app, msg.media.originalName)
                media.refreshOffers()
            }
            Inbound.DeviceRevoked -> onRevoked()
            is Inbound.Error -> Log.w("Lab", "server error: ${msg.error}")
            Inbound.Pong, is Inbound.Unknown -> Unit
        }
    }

    private fun runCommand(cmd: Inbound.Command) {
        val snap = deviceInfo.snapshot()
        val (ok, result) = if (cmd.action in Diagnostics.ACTIONS) {
            Diagnostics.run(cmd.action, snap, sessions.active.value.values.map { it.type.wire }, foreground)
        } else {
            false to mapOf("error" to JsonPrimitive("unsupported action"))
        }
        socket.send(Protocol.commandResult(cmd.commandId, ok, result))
        log("Answered diagnostic '${cmd.action}'")
    }

    private fun onRevoked() {
        log("This device's lab authorization was REVOKED by an administrator")
        sessions.stopAll("device authorization revoked")
        disconnect()
        toast("Lab authorization revoked by administrator")
    }

    fun removeConsent(sessionId: String) = _consent.update { list -> list.filterNot { it.sessionId == sessionId } }

    fun refreshHistory() {
        scope.launch {
            try {
                _history.value = api.sessions()
            } catch (e: Exception) {
                Log.w("Lab", "history: ${e.message}")
            }
        }
    }

    fun formatTime(ms: Long): String = SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(Date(ms))

    val isEmulator: Boolean get() = Build.FINGERPRINT.contains("generic") || Build.MODEL.contains("sdk_gphone")
}
