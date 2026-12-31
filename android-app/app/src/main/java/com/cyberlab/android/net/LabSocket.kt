package com.cyberlab.android.net

import android.util.Log
import com.cyberlab.android.core.Backoff
import com.cyberlab.android.core.Inbound
import com.cyberlab.android.core.Protocol
import com.cyberlab.android.core.ServerUrl
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener

enum class LinkState { DISCONNECTED, CONNECTING, CONNECTED, REVOKED }

/**
 * Authenticated WSS connection to /ws/devices/{id} with automatic reconnection
 * (exponential backoff + jitter). Authentication uses the device JWT in the
 * Authorization header - never in the URL.
 */
class LabSocket(private val api: ApiClient, private val creds: CredentialProvider, private val scope: CoroutineScope) {
    private val _state = MutableStateFlow(LinkState.DISCONNECTED)
    val state: StateFlow<LinkState> = _state
    private val _inbound = MutableSharedFlow<Inbound>(extraBufferCapacity = 256)
    val inbound: SharedFlow<Inbound> = _inbound

    private var ws: WebSocket? = null
    private var loop: Job? = null
    private val backoff = Backoff()
    @Volatile private var wanted = false
    @Volatile private var closedSignal: kotlinx.coroutines.CompletableDeferred<Unit>? = null

    fun start() {
        if (loop?.isActive == true) return
        wanted = true
        loop = scope.launch {
            while (isActive && wanted) {
                _state.value = LinkState.CONNECTING
                val closed = kotlinx.coroutines.CompletableDeferred<Unit>()
                closedSignal = closed
                try {
                    val token = api.refreshToken() // fresh short-lived token for each connection
                    val url = ServerUrl.toWebSocket(creds.baseUrl!!) + "/ws/devices/${creds.deviceId}"
                    val req = Request.Builder().url(url).header("Authorization", "Bearer $token").build()
                    ws = api.http.newWebSocket(req, Listener(closed))
                    closed.await()
                } catch (e: ApiException) {
                    Log.w(TAG, "auth failed: ${e.code} ${e.message}")
                    if (e.code == 403) {
                        _state.value = LinkState.REVOKED
                        _inbound.tryEmit(Inbound.DeviceRevoked)
                        wanted = false
                        return@launch
                    }
                } catch (e: Exception) {
                    Log.w(TAG, "connect failed: ${e.message}")
                }
                ws = null
                if (_state.value != LinkState.REVOKED) _state.value = LinkState.DISCONNECTED
                if (!wanted) break
                delay(backoff.nextDelayMs())
            }
        }
    }

    /** Force an immediate reconnect attempt (e.g. network became available). */
    fun kick() {
        if (_state.value == LinkState.CONNECTED) return
        backoff.reset()
        closedSignal?.complete(Unit)
    }

    fun stop() {
        wanted = false
        ws?.close(1000, "client stop")
        closedSignal?.complete(Unit)
        loop?.cancel()
        _state.value = LinkState.DISCONNECTED
    }

    fun send(text: String): Boolean = ws?.send(text) ?: false

    private inner class Listener(private val closed: kotlinx.coroutines.CompletableDeferred<Unit>) : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            backoff.reset()
            _state.value = LinkState.CONNECTED
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            val msg = Protocol.parse(text)
            if (msg is Inbound.DeviceRevoked) {
                wanted = false
                _state.value = LinkState.REVOKED
            }
            _inbound.tryEmit(msg)
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(code, reason)
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            if (code == 1008) Log.w(TAG, "server rejected connection (policy)")
            closed.complete(Unit)
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            Log.w(TAG, "ws failure: ${t.message}")
            closed.complete(Unit)
        }
    }

    companion object {
        private const val TAG = "LabSocket"
    }
}
