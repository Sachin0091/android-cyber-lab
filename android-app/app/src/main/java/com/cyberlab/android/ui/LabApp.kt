package com.cyberlab.android.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountBox
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.background
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.cyberlab.android.Lab
import com.cyberlab.android.LabActions
import com.cyberlab.android.core.ConsentRequest
import com.cyberlab.android.core.SessionType
import com.cyberlab.android.ui.screens.FilesScreen
import com.cyberlab.android.ui.screens.HomeScreen
import com.cyberlab.android.ui.screens.MediaScreen
import com.cyberlab.android.ui.screens.PermissionsScreen
import com.cyberlab.android.ui.screens.SessionsScreen
import com.cyberlab.android.ui.screens.SetupScreen
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

val Cyan = Color(0xFF22D3EE)
val Rose = Color(0xFFF43F5E)
val Emerald = Color(0xFF34D399)
val Amber = Color(0xFFF59E0B)
val Muted = Color(0xFF8B98AD)

@Composable
fun LabTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Cyan,
            onPrimary = Color(0xFF04131A),
            secondary = Color(0xFFA78BFA),
            error = Rose,
            background = Color(0xFF0A0E17),
            surface = Color(0xFF111827),
            surfaceVariant = Color(0xFF1F2A3C),
            onSurface = Color(0xFFE2E8F0),
            onSurfaceVariant = Muted,
        ),
    ) { Surface(color = MaterialTheme.colorScheme.background, content = content) }
}

private data class Tab(val label: String, val icon: ImageVector)

private val TABS = listOf(
    Tab("Home", Icons.Filled.Home),
    Tab("Sessions", Icons.Filled.PlayArrow),
    Tab("Media", Icons.Filled.AccountBox),
    Tab("Files", Icons.Filled.List),
    Tab("Permissions", Icons.Filled.Lock),
)

@Composable
fun LabApp(actions: LabActions) {
    val enrolled by Lab.enrolled.collectAsStateWithLifecycle()
    val message by Lab.userMessage.collectAsStateWithLifecycle()
    val consent by Lab.consentQueue.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }
    var tab by rememberSaveable { mutableIntStateOf(0) }

    LaunchedEffect(message) {
        message?.let {
            snackbar.showSnackbar(it)
            Lab.toast(null)
        }
    }

    if (!enrolled) {
        Scaffold(snackbarHost = { SnackbarHost(snackbar) }) { p -> SetupScreen(Modifier.padding(p)) }
        return
    }

    Scaffold(
        snackbarHost = { SnackbarHost(snackbar) },
        bottomBar = {
            NavigationBar(containerColor = Color(0xFF0F1623)) {
                TABS.forEachIndexed { i, t ->
                    NavigationBarItem(selected = tab == i, onClick = { tab = i }, icon = { Icon(t.icon, t.label) }, label = { Text(t.label, fontSize = 11.sp) })
                }
            }
        },
    ) { p ->
        val m = Modifier.padding(p).fillMaxSize()
        when (tab) {
            0 -> HomeScreen(m)
            1 -> SessionsScreen(m, actions)
            2 -> MediaScreen(m, actions)
            3 -> FilesScreen(m, actions)
            else -> PermissionsScreen(m, actions)
        }
    }

    consent.firstOrNull()?.let { ConsentDialog(it, actions) }
}

/** The on-device consent gate. A dashboard request can never start capture without this. */
@Composable
fun ConsentDialog(req: ConsentRequest, actions: LabActions) {
    val scope = rememberCoroutineScope()
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(req.sessionId) {
        while (true) {
            now = System.currentTimeMillis()
            if (now >= req.deadlineEpochMs) {
                Lab.sessions.deny(req, "no response before consent deadline")
                break
            }
            delay(500)
        }
    }
    val remaining = ((req.deadlineEpochMs - now) / 1000).coerceAtLeast(0)
    val what = when (req.type) {
        SessionType.SCREEN -> "everything shown on your screen (Android will also ask you to confirm)"
        SessionType.CAMERA -> "live video from your camera"
        SessionType.MICROPHONE -> "live audio from your microphone"
        SessionType.LOCATION -> "your device location, updated every few seconds"
    }
    AlertDialog(
        onDismissRequest = {},
        title = { Text("Allow ${req.type.label}?") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("${req.requestedBy} on the Security Lab dashboard is asking to receive $what.")
                Text("• A notification stays visible for the whole session\n• You can stop it at any time\n• It ends automatically after the lab's maximum duration",
                    color = Muted, fontSize = 13.sp)
                Text("Auto-deny in ${remaining}s", color = Amber, fontSize = 12.sp)
            }
        },
        confirmButton = {
            Button(onClick = {
                scope.launch {
                    val (ok, data) = actions.prepareSession(req.type)
                    if (ok) Lab.sessions.approve(req, data)
                    else Lab.sessions.deny(req, if (req.type == SessionType.SCREEN) "Android screen-capture dialog cancelled" else "permission not granted")
                }
            }) { Text("Allow") }
        },
        dismissButton = {
            OutlinedButton(onClick = { Lab.sessions.deny(req, "denied by device user") }) { Text("Deny") }
        },
    )
}

// ---------------------------------------------------------------- shared components
@Composable
fun Section(title: String, modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Card(
        modifier = modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title.uppercase(), color = Muted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 1.sp)
            content()
        }
    }
}

@Composable
fun KeyValue(k: String, v: String, valueColor: Color = MaterialTheme.colorScheme.onSurface) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(k, color = Muted, fontSize = 14.sp)
        Spacer(Modifier.width(12.dp))
        Text(v, color = valueColor, fontSize = 14.sp)
    }
}

@Composable
fun Dot(color: Color) {
    Spacer(Modifier.size(10.dp).clip(CircleShape).background(color))
}

@Composable
fun StatusLine(color: Color, text: String) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Dot(color)
        Text(text)
    }
}

@Composable
fun ScreenList(modifier: Modifier, title: String, subtitle: String? = null, content: LazyListScope.() -> Unit) {
    LazyColumn(modifier, contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Column {
                Text(title, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold)
                subtitle?.let { Text(it, color = Muted, fontSize = 13.sp) }
            }
        }
        content()
    }
}

@Composable
fun DangerButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier) {
    Button(onClick = onClick, modifier = modifier, colors = ButtonDefaults.buttonColors(containerColor = Rose, contentColor = Color.White)) { Text(text) }
}
