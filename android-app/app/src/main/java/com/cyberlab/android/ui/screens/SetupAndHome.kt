package com.cyberlab.android.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.cyberlab.android.BuildConfig
import com.cyberlab.android.Lab
import com.cyberlab.android.core.Format
import com.cyberlab.android.device.Diagnostics
import com.cyberlab.android.net.LinkState
import com.cyberlab.android.ui.Amber
import com.cyberlab.android.ui.Cyan
import com.cyberlab.android.ui.DangerButton
import com.cyberlab.android.ui.Emerald
import com.cyberlab.android.ui.KeyValue
import com.cyberlab.android.ui.Muted
import com.cyberlab.android.ui.Rose
import com.cyberlab.android.ui.ScreenList
import com.cyberlab.android.ui.Section
import com.cyberlab.android.ui.StatusLine
import kotlinx.coroutines.launch

@Composable
fun SetupScreen(modifier: Modifier) {
    var server by remember { mutableStateOf(BuildConfig.DEFAULT_SERVER_URL) }
    var code by remember { mutableStateOf("") }
    var name by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()

    Column(
        modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Text("Android Security Lab", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold, color = Cyan)
        Text("University cybersecurity demonstration app", color = Muted)
        Section("What this app does") {
            Text(
                "• Registers this phone with your lab's monitoring server\n" +
                    "• Sends basic telemetry (battery, network, storage, app permissions)\n" +
                    "• Screen, camera, microphone and location are shared ONLY after you approve each session, " +
                    "always with a visible notification and a Stop button\n" +
                    "• Photos and files are shared only when you pick them\n" +
                    "• It never runs commands, hides itself, or starts on boot",
                fontSize = 14.sp,
            )
        }
        OutlinedTextField(server, { server = it.trim() }, label = { Text("Lab server URL") },
            placeholder = { Text("https://192.168.1.20:8443") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
        OutlinedTextField(code, { code = it.trim().uppercase() }, label = { Text("Enrollment code (from dashboard Settings)") },
            placeholder = { Text("ENR-XXXXXXXXXXXX") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
            keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters))
        OutlinedTextField(name, { name = it.take(120) }, label = { Text("Device name (optional)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        error?.let { Text(it, color = Rose) }
        Button(
            onClick = {
                busy = true
                error = null
                scope.launch {
                    Lab.enroll(server, code, name).onFailure { error = it.message ?: it.javaClass.simpleName }
                    busy = false
                }
            },
            enabled = !busy && server.isNotBlank() && code.length >= 8,
            modifier = Modifier.fillMaxWidth(),
        ) {
            if (busy) CircularProgressIndicator(Modifier.padding(end = 8.dp), strokeWidth = 2.dp)
            Text("Enroll this phone")
        }
        Text(
            "Debug builds trust user-installed CA certificates so you can use the lab's local HTTPS certificate. " +
                "Release builds require a publicly trusted certificate.",
            color = Muted, fontSize = 12.sp,
        )
    }
}

@Composable
fun HomeScreen(modifier: Modifier) {
    val link by Lab.link.collectAsStateWithLifecycle()
    val snap by Lab.snapshot.collectAsStateWithLifecycle()
    val last by Lab.lastHeartbeat.collectAsStateWithLifecycle()
    val active by Lab.sessions.active.collectAsStateWithLifecycle()
    val log by Lab.activityLog.collectAsStateWithLifecycle()
    var diag by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var confirmUnenroll by remember { mutableStateOf(false) }

    ScreenList(modifier, "Android Security Lab", Lab.labIdentifier) {
        item {
            Section("Backend connection") {
                val (color, text) = when (link) {
                    LinkState.CONNECTED -> Emerald to "Connected (WSS, authenticated)"
                    LinkState.CONNECTING -> Amber to "Connecting…"
                    LinkState.DISCONNECTED -> Rose to "Offline - retrying automatically"
                    LinkState.REVOKED -> Rose to "Authorization revoked by administrator"
                }
                StatusLine(color, text)
                KeyValue("Server", Lab.serverUrl ?: "—")
                KeyValue("Last heartbeat", last?.let { Lab.formatTime(it) } ?: "—")
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { Lab.connect(); Lab.socket.kick() }) { Text("Reconnect") }
                    OutlinedButton(onClick = { Lab.scope.launch { Lab.sendHeartbeat() } }) { Text("Send heartbeat") }
                }
            }
        }
        if (active.isNotEmpty()) {
            item {
                Section("● Active sessions") {
                    active.values.forEach { s ->
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Column {
                                Text(s.type.label, color = Rose, fontWeight = FontWeight.SemiBold)
                                Text("for ${s.initiatedBy} · ${s.stream}", color = Muted, fontSize = 12.sp)
                            }
                            DangerButton("Stop", { Lab.sessions.stop(s.id) })
                        }
                    }
                }
            }
        }
        item {
            Section("Device information") {
                snap?.let { s ->
                    KeyValue("Manufacturer", s.manufacturer)
                    KeyValue("Model", s.model)
                    KeyValue("Android", "${s.androidVersion} (API ${s.sdkInt})")
                    KeyValue("Security patch", s.securityPatch)
                    KeyValue("Battery", "${s.batteryLevel ?: "—"}%${if (s.charging == true) " · charging" else ""}")
                    KeyValue("Network", "${s.networkType}${if (s.networkValidated) " · validated" else ""}${if (s.metered) " · metered" else ""}")
                    KeyValue("Storage free", "${Format.bytes(s.storageFree)} / ${Format.bytes(s.storageTotal)}")
                    KeyValue("App version", s.appVersion)
                }
            }
        }
        item {
            Section("Device diagnostics (predefined only)") {
                Text("These fixed checks are the only actions the dashboard can trigger. No shell commands exist.", color = Muted, fontSize = 12.sp)
                OutlinedButton(onClick = {
                    val s = Lab.deviceInfo.snapshot()
                    diag = Diagnostics.ACTIONS.associateWith { a ->
                        Diagnostics.run(a, s, active.values.map { it.type.wire }, true).second.entries.joinToString(", ") { "${it.key}=${it.value}" }
                    }
                }) { Text("Run all diagnostics locally") }
                diag.forEach { (k, v) ->
                    Text(k, fontFamily = FontFamily.Monospace, fontSize = 12.sp, color = Cyan)
                    Text(v, fontFamily = FontFamily.Monospace, fontSize = 12.sp, color = Muted)
                }
            }
        }
        item {
            Section("Activity on this phone") {
                if (log.isEmpty()) Text("No activity yet", color = Muted)
                log.take(25).forEach {
                    Text("${Lab.formatTime(it.time)}  ${it.text}", fontSize = 12.sp)
                    HorizontalDivider(color = MaterialTheme.colorScheme.surfaceVariant)
                }
            }
        }
        item {
            OutlinedButton(onClick = { confirmUnenroll = true }, modifier = Modifier.fillMaxWidth()) {
                Text("Unenroll & delete lab credentials", color = Rose)
            }
        }
    }
    if (confirmUnenroll) {
        AlertDialog(
            onDismissRequest = { confirmUnenroll = false },
            title = { Text("Unenroll this phone?") },
            text = { Text("Stops every session, disconnects and deletes the device secret. You will need a new enrollment code.") },
            confirmButton = { TextButton(onClick = { confirmUnenroll = false; Lab.unenroll() }) { Text("Unenroll", color = Rose) } },
            dismissButton = { TextButton(onClick = { confirmUnenroll = false }) { Text("Cancel") } },
        )
    }
}
