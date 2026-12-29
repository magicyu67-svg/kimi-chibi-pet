package com.kimi.desktoppet.bridge

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.drawable.Icon
import android.os.Build
import android.os.Bundle
import android.util.Log

class NotificationController(private val context: Context) {
    companion object {
        const val STATUS_NOTIFICATION_ID = 4101
        private const val LEGACY_ALERT_NOTIFICATION_ID = 4102
        private const val STATUS_CHANNEL_ID = "pet_status"
        private const val KEY_STATUS_CHANNEL_ID = "pet_status_key"
        private const val LEGACY_ALERT_CHANNEL_ID = "pet_alerts"
        private const val GREEN = "#22C55E"
        private const val BLUE = "#3B82F6"
        private const val YELLOW = "#EAB308"
        private const val RED = "#EF4444"
        private const val GRAY = "#667085"
    }

    private val manager = context.getSystemService(NotificationManager::class.java)
    private val contentIntent = PendingIntent.getActivity(
        context,
        0,
        Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK
        },
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    init {
        manager.createNotificationChannel(
            NotificationChannel(STATUS_CHANNEL_ID, context.getString(R.string.notification_channel_status), NotificationManager.IMPORTANCE_LOW).apply {
                description = context.getString(R.string.notification_channel_status_description)
                setShowBadge(false)
            }
        )
        manager.createNotificationChannel(
            NotificationChannel(KEY_STATUS_CHANNEL_ID, context.getString(R.string.notification_channel_key), NotificationManager.IMPORTANCE_HIGH).apply {
                description = context.getString(R.string.notification_channel_key_description)
                enableVibration(true)
            }
        )
        manager.cancel(LEGACY_ALERT_NOTIFICATION_ID)
        manager.deleteNotificationChannel(LEGACY_ALERT_CHANNEL_ID)
    }

    fun waitingNotification(): Notification = buildNotification(
        packet = null,
        receivedAt = System.currentTimeMillis(),
        disconnected = false,
    )

    fun showDisconnected() {
        manager.cancel(LEGACY_ALERT_NOTIFICATION_ID)
        manager.notify(
            STATUS_NOTIFICATION_ID,
            buildNotification(null, System.currentTimeMillis(), disconnected = true)
        )
    }

    fun update(packet: StatusPacket, receivedAt: Long, alert: Boolean) {
        manager.cancel(LEGACY_ALERT_NOTIFICATION_ID)
        if (alert) manager.cancel(STATUS_NOTIFICATION_ID)
        manager.notify(
            STATUS_NOTIFICATION_ID,
            buildNotification(packet, receivedAt, disconnected = false, alert = alert)
        )
    }

    fun cancelAll() {
        manager.cancel(STATUS_NOTIFICATION_ID)
        manager.cancel(LEGACY_ALERT_NOTIFICATION_ID)
    }

    private fun buildNotification(packet: StatusPacket?, receivedAt: Long, disconnected: Boolean, alert: Boolean = false): Notification {
        val state = packet?.state ?: "idle"
        val pct = contextPct(packet)
        val color = if (disconnected) Color.parseColor(GRAY) else stateColor(state, pct)
        val title = when {
            disconnected -> context.getString(R.string.state_disconnected)
            packet == null -> context.getString(R.string.notification_waiting_computer)
            state == "running" -> context.getString(R.string.state_running)
            state == "success" -> context.getString(R.string.state_success)
            state == "permission" -> context.getString(R.string.state_permission)
            state == "error" -> context.getString(R.string.state_error)
            else -> context.getString(R.string.state_idle)
        }
        val contextMessage = when {
            disconnected -> context.getString(R.string.notification_waiting_reconnect)
            pct == null -> context.getString(R.string.context_notification_waiting)
            packet?.contextUsed != null && packet.contextMax != null ->
                context.getString(R.string.context_percent_tokens, pct, packet.contextUsed, packet.contextMax)
            else -> context.getString(R.string.context_percent, pct)
        }
        val stateMessage = when {
            state == "error" -> packet?.detail ?: packet?.action
            state == "success" || state == "permission" -> packet?.action
            else -> null
        }
        val message = if (!stateMessage.isNullOrBlank() && !disconnected) {
            "$stateMessage · $contextMessage"
        } else {
            contextMessage
        }
        val sourceName = packet?.sourceName?.trim()?.takeIf { it.isNotEmpty() }
            ?: context.getSharedPreferences("pairing", Context.MODE_PRIVATE)
                .getString("source_name", "")
                ?.trim()
                ?.takeIf { it.isNotEmpty() }
            ?: context.getString(R.string.app_name)
        val requestPromoted = packet != null || disconnected
        val canPromote = Build.VERSION.SDK_INT >= 36 && manager.canPostPromotedNotifications()
        val channelId = if (state in setOf("success", "permission", "error")) KEY_STATUS_CHANNEL_ID else STATUS_CHANNEL_ID
        val builder = Notification.Builder(context, channelId)
            .setSmallIcon(R.drawable.ic_pet_notification)
            .setContentTitle(title)
            .setContentText(message)
            .setSubText(sourceName)
            .setContentIntent(contentIntent)
            .setWhen(receivedAt)
            .setShowWhen(true)
            .setColor(color)
            .setVisibility(Notification.VISIBILITY_PRIVATE)
            .setCategory(Notification.CATEGORY_PROGRESS)
            .setOnlyAlertOnce(!alert)
            .setOngoing(true)
            .setAutoCancel(false)
            .addAction(Notification.Action.Builder(null, context.getString(R.string.notification_view_details), contentIntent).build())

        if (Build.VERSION.SDK_INT >= 36) {
            val segments = List(4) {
                Notification.ProgressStyle.Segment(25).setColor(color)
            }
            builder.setStyle(
                Notification.ProgressStyle()
                    .setStyledByProgress(true)
                    .setProgress(pct ?: 0)
                    .setProgressSegments(segments)
                    .setProgressTrackerIcon(Icon.createWithResource(context, R.drawable.ic_pet_tracker))
            )
            if (requestPromoted) {
                builder.addExtras(Bundle().apply {
                    putBoolean("android.requestPromotedOngoing", true)
                    putString("android.shortCriticalText", if (state == "running" && pct != null) "$pct%" else title)
                })
            }
        } else {
            builder.setProgress(100, pct ?: 0, packet == null || pct == null)
        }
        val notification = builder.build()
        if (Build.VERSION.SDK_INT >= 36 && requestPromoted) {
            Log.d(
                "DesktopPetBridge",
                "LiveUpdate state=${if (disconnected) "disconnected" else state} pct=$pct alert=$alert channel=$channelId color=${String.format("#%08x", color)} canPromote=$canPromote promotable=${notification.hasPromotableCharacteristics()}"
            )
        }
        return notification
    }

    private fun contextPct(packet: StatusPacket?): Int? {
        if (packet == null) return null
        packet.contextPct?.let { return it.coerceIn(0, 100) }
        val used = packet.contextUsed ?: return null
        val max = packet.contextMax ?: return null
        if (max <= 0) return null
        return (used * 100 / max).toInt().coerceIn(0, 100)
    }

    private fun stateColor(state: String, pct: Int?): Int = Color.parseColor(
        when {
            state == "permission" || state == "error" -> RED
            state == "idle" || pct == null -> GRAY
            pct < 25 -> GREEN
            pct < 50 -> BLUE
            pct < 75 -> YELLOW
            else -> RED
        }
    )
}
