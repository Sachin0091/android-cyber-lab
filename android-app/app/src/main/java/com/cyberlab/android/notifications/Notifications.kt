package com.cyberlab.android.notifications

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.cyberlab.android.MainActivity
import com.cyberlab.android.R
import com.cyberlab.android.core.SessionType
import com.cyberlab.android.session.LabSessionService

object Notifications {
    const val CH_SESSIONS = "lab_sessions"
    const val CH_REQUESTS = "lab_requests"
    const val CH_FILES = "lab_files"
    const val SESSION_NOTIFICATION_ID = 4201

    fun createChannels(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannels(
            listOf(
                NotificationChannel(CH_SESSIONS, "Active lab sessions", NotificationManager.IMPORTANCE_DEFAULT).apply {
                    description = "Always shown while the screen, camera, microphone or location is being shared"
                    setShowBadge(true)
                },
                NotificationChannel(CH_REQUESTS, "Session requests", NotificationManager.IMPORTANCE_HIGH).apply {
                    description = "A lab operator asks for your permission to start a session"
                },
                NotificationChannel(CH_FILES, "Files offered by the lab", NotificationManager.IMPORTANCE_DEFAULT),
            ),
        )
    }

    private fun openApp(ctx: Context, code: Int): PendingIntent = PendingIntent.getActivity(
        ctx, code, Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    private fun stopIntent(ctx: Context, sessionId: String?, code: Int): PendingIntent = PendingIntent.getService(
        ctx, code,
        Intent(ctx, LabSessionService::class.java).setAction(LabSessionService.ACTION_STOP).apply {
            sessionId?.let { putExtra(LabSessionService.EXTRA_SESSION_ID, it) }
        },
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    fun sessionNotification(ctx: Context, running: Map<String, SessionType>): Notification {
        val labels = running.values.joinToString(" + ") { it.label }
        val b = NotificationCompat.Builder(ctx, CH_SESSIONS)
            .setSmallIcon(R.drawable.ic_stat_lab)
            .setContentTitle("● Sharing with Security Lab: ${labels.ifEmpty { "starting…" }}")
            .setContentText("You approved this session. Tap Stop at any time.")
            .setStyle(NotificationCompat.BigTextStyle().bigText(
                "Active: $labels\nThe lab dashboard can see this while the session runs. Stopping ends it immediately.",
            ))
            .setOngoing(true)
            .setCategory(NotificationCompat.CATEGORY_SERVICE)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .setPriority(NotificationCompat.PRIORITY_DEFAULT)
            .setColor(0xFFF43F5E.toInt())
            .setContentIntent(openApp(ctx, 1))
        running.entries.take(2).forEachIndexed { i, (id, type) ->
            b.addAction(0, "Stop ${type.label.lowercase()}", stopIntent(ctx, id, 100 + i))
        }
        b.addAction(0, "Stop all", stopIntent(ctx, null, 99))
        return b.build()
    }

    private fun canNotify(ctx: Context) =
        android.os.Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    fun consentRequest(ctx: Context, sessionId: String, type: SessionType, requestedBy: String) {
        if (!canNotify(ctx)) return
        val n = NotificationCompat.Builder(ctx, CH_REQUESTS)
            .setSmallIcon(R.drawable.ic_stat_lab)
            .setContentTitle("$requestedBy requests ${type.label}")
            .setContentText("Open the app to Allow or Deny. Nothing is shared unless you allow it.")
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setCategory(NotificationCompat.CATEGORY_CALL)
            .setAutoCancel(true)
            .setContentIntent(openApp(ctx, 2))
            .build()
        try {
            NotificationManagerCompat.from(ctx).notify(sessionId.hashCode(), n)
        } catch (e: SecurityException) {
            // notification permission revoked - in-app dialog still shows
        }
    }

    fun cancelConsent(ctx: Context, sessionId: String) = NotificationManagerCompat.from(ctx).cancel(sessionId.hashCode())

    fun fileOffered(ctx: Context, name: String) {
        if (!canNotify(ctx)) return
        val n = NotificationCompat.Builder(ctx, CH_FILES)
            .setSmallIcon(R.drawable.ic_stat_lab)
            .setContentTitle("The lab offered a file")
            .setContentText("$name - open Files to review and save it")
            .setAutoCancel(true)
            .setContentIntent(openApp(ctx, 3))
            .build()
        try {
            NotificationManagerCompat.from(ctx).notify(name.hashCode(), n)
        } catch (e: SecurityException) {
        }
    }
}
