package com.cyberlab.android.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.cyberlab.android.Lab
import com.cyberlab.android.LabActions
import com.cyberlab.android.core.Format
import com.cyberlab.android.core.SessionType
import com.cyberlab.android.media.UploadState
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

private val EXPLAIN = mapOf(
    SessionType.SCREEN to "Shares your screen via MediaProjection. Android shows its own capture dialog and a cast indicator.",
    SessionType.CAMERA to "Streams the back camera through CameraX. Android shows the green camera indicator.",
    SessionType.MICROPHONE to "Streams microphone audio. Android shows the microphone indicator.",
    SessionType.LOCATION to "Sends your location every few seconds while the session runs (foreground only).",
)

@Composable
fun SessionsScreen(modifier: Modifier, actions: LabActions) {
    val active by Lab.sessions.active.collectAsStateWithLifecycle()
    val history by Lab.history.collectAsStateWithLifecycle()
    val scope = rememberCoroutineScope()
    LaunchedEffect(Unit) { Lab.refreshHistory() }

    ScreenList(modifier, "Sessions", "Start a demonstration yourself, or approve requests from the dashboard.") {
        items(SessionType.entries.toList()) { type ->
            val running = active.values.firstOrNull { it.type == type }
            Section(type.label) {
                Text(EXPLAIN[type] ?: "", color = Muted, fontSize = 13.sp)
                if (running != null) {
                    StatusLine(Rose, "LIVE · ${running.stream}")
                    DangerButton("Stop ${type.label.lowercase()}", { Lab.sessions.stop(running.id) }, Modifier.fillMaxWidth())
                } else {
                    Button(onClick = {
                        scope.launch {
                            val (ok, data) = actions.prepareSession(type)
                            if (ok) Lab.sessions.startOwn(type, data) else Lab.toast("Not started - permission or system consent declined")
                        }
                    }, modifier = Modifier.fillMaxWidth()) { Text("Start ${type.label.lowercase()}") }
                }
            }
        }
        item {
            Section("Session history") {
                if (history.isEmpty()) Text("No sessions yet", color = Muted)
                history.take(30).forEach { s ->
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Column(Modifier.weight(1f)) {
                            Text(s.type?.label ?: s.sessionType, fontWeight = FontWeight.Medium)
                            Text("${s.requestedBy ?: s.initiatedBy} · ${s.createdAt.take(19).replace('T', ' ')}", color = Muted, fontSize = 12.sp)
                            s.endReason?.let { Text(it, color = Muted, fontSize = 11.sp) }
                        }
                        Text(s.status, color = when (s.status) { "active" -> Emerald; "pending" -> Amber; "denied", "failed" -> Rose; else -> Muted })
                    }
                    HorizontalDivider(color = MaterialTheme.colorScheme.surfaceVariant)
                }
            }
        }
    }
}

@Composable
fun MediaScreen(modifier: Modifier, actions: LabActions) {
    val picked by Lab.media.picked.collectAsStateWithLifecycle()
    ScreenList(modifier, "Media", "Uses the Android Photo Picker: the app only ever sees the items you select.") {
        item {
            Section("Select photos & videos") {
                Text("No storage permission is needed or requested. Selecting does not upload - you choose what to upload.", color = Muted, fontSize = 13.sp)
                Button(onClick = { actions.pickMedia() }, modifier = Modifier.fillMaxWidth()) { Text("Pick photos & videos") }
                if (picked.any { it.state == UploadState.SELECTED }) {
                    OutlinedButton(onClick = { picked.filter { it.state == UploadState.SELECTED }.forEach { Lab.media.upload(it) } },
                        modifier = Modifier.fillMaxWidth()) { Text("Upload all selected (${picked.count { it.state == UploadState.SELECTED }})") }
                }
            }
        }
        items(picked, key = { it.uri.toString() }) { item ->
            Section(item.name) {
                KeyValue("Type", item.mimeType)
                KeyValue("Size", Format.bytes(item.sizeBytes.takeIf { it >= 0 }))
                if (item.width != null) KeyValue("Resolution", "${item.width}×${item.height}")
                item.durationMs?.let { KeyValue("Duration", "${it / 1000}s") }
                val (c, t) = when (item.state) {
                    UploadState.SELECTED -> Muted to "Selected (not uploaded)"
                    UploadState.UPLOADING -> Amber to "Uploading…"
                    UploadState.UPLOADED -> Emerald to "Uploaded to lab"
                    UploadState.FAILED -> Rose to "Failed: ${item.error}"
                }
                StatusLine(c, t)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (item.state == UploadState.SELECTED || item.state == UploadState.FAILED) {
                        Button(onClick = { Lab.media.upload(item) }) { Text("Upload") }
                    }
                    TextButton(onClick = { Lab.media.removePicked(item) }) { Text("Remove") }
                }
            }
        }
    }
}

@Composable
fun FilesScreen(modifier: Modifier, actions: LabActions) {
    val dir by Lab.media.directory.collectAsStateWithLifecycle()
    val entries by Lab.media.entries.collectAsStateWithLifecycle()
    val states by Lab.media.fileStates.collectAsStateWithLifecycle()
    val offers by Lab.media.offers.collectAsStateWithLifecycle()
    LaunchedEffect(dir) { Lab.media.refreshDirectory(); Lab.media.refreshOffers() }

    ScreenList(modifier, "Files", "Storage Access Framework: you choose one folder; the app sees nothing else.") {
        item {
            Section("Folder access") {
                if (dir == null) {
                    Text("No folder selected.", color = Muted)
                    Button(onClick = { actions.pickDirectory() }, modifier = Modifier.fillMaxWidth()) { Text("Choose folder") }
                } else {
                    KeyValue("Folder", Lab.media.directoryName())
                    KeyValue("Entries", entries.size.toString())
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { actions.pickDirectory() }) { Text("Change") }
                        OutlinedButton(onClick = { Lab.media.refreshDirectory() }) { Text("Refresh") }
                        TextButton(onClick = { Lab.media.forgetDirectory() }) { Text("Revoke", color = Rose) }
                    }
                    Button(onClick = { Lab.media.shareListing() }, modifier = Modifier.fillMaxWidth(), enabled = entries.isNotEmpty()) {
                        Text("Share this folder's listing with the lab")
                    }
                }
            }
        }
        if (offers.isNotEmpty()) {
            item {
                Section("Files offered by the lab") {
                    offers.forEach { o ->
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(o.originalName, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                Text("${Format.bytes(o.sizeBytes)} · from ${o.uploadedBy}", color = Muted, fontSize = 12.sp)
                            }
                            OutlinedButton(onClick = { Lab.media.saveOffer(o) }, enabled = dir != null) { Text("Save") }
                        }
                    }
                }
            }
        }
        items(entries, key = { it.uri.toString() }) { e ->
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text((if (e.isDirectory) "📁 " else "📄 ") + e.name, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(if (e.isDirectory) "folder" else "${e.mimeType} · ${Format.bytes(e.sizeBytes)}", color = Muted, fontSize = 12.sp)
                }
                if (!e.isDirectory) {
                    when (states[e.uri]) {
                        UploadState.UPLOADING -> Text("uploading…", color = Amber, fontSize = 12.sp)
                        UploadState.UPLOADED -> Text("uploaded", color = Emerald, fontSize = 12.sp)
                        else -> TextButton(onClick = { Lab.media.uploadEntry(e) }) { Text("Upload", color = Cyan) }
                    }
                }
            }
        }
    }
}

@Composable
fun PermissionsScreen(modifier: Modifier, actions: LabActions) {
    val states by Lab.permissionStates.collectAsStateWithLifecycle()
    val scope = rememberCoroutineScope()
    ScreenList(modifier, "Permission monitor", "Every change is reported to the lab as a security event.") {
        items(Lab.permissions.specs) { spec ->
            val state = states[spec.key] ?: "unknown"
            Section(spec.label) {
                Text(spec.rationale, color = Muted, fontSize = 13.sp)
                StatusLine(
                    when (state) { "granted" -> Emerald; "denied" -> Rose; "unavailable" -> Muted; else -> Amber },
                    state.replace('_', ' '),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (spec.permission != null && state != "granted") {
                        Button(onClick = { scope.launch { actions.ensurePermissions(listOf(spec.permission)); Lab.scope.launch { Lab.sendHeartbeat() } } }) {
                            Text("Grant")
                        }
                    }
                    if (spec.permission != null) OutlinedButton(onClick = { actions.openAppSettings() }) { Text(if (state == "granted") "Revoke in Settings" else "Settings") }
                }
            }
        }
        item {
            Text(
                "Tip for the demo: grant camera + microphone + location and watch the dashboard raise a " +
                    "'dangerous permission combination' alert - a classic stalkerware indicator.",
                color = Muted, fontSize = 12.sp,
            )
        }
    }
}
