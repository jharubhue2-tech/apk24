package com.live24.studio

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import androidx.core.app.NotificationCompat
import com.arthenica.ffmpegkit.FFmpegKit
import com.arthenica.ffmpegkit.FFmpegSession
import com.arthenica.ffmpegkit.ReturnCode
import java.io.File
import java.text.SimpleDateFormat
import java.util.ArrayDeque
import java.util.Date
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean

object StreamRuntimeState {
    @Volatile var status: String = "IDLE"
    @Volatile var isRunning: Boolean = false
    @Volatile var startTimeMs: Long = 0L
    @Volatile var reconnects: Int = 0
    @Volatile var fps: String = "-"
    @Volatile var bitrate: String = "-"
    @Volatile var speed: String = "-"
    @Volatile var busyTask: String = ""

    private val logs = ArrayDeque<String>(120)
    private val listeners = mutableSetOf<() -> Unit>()

    @Synchronized
    fun addLog(msg: String) {
        val ts = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())
        if (logs.size >= 120) logs.removeFirst()
        logs.addLast("[$ts] $msg")
        notifyChanged()
    }

    @Synchronized
    fun getLogsText(): String = logs.joinToString("\n")

    @Synchronized
    fun register(cb: () -> Unit) {
        listeners.add(cb)
    }

    @Synchronized
    fun unregister(cb: () -> Unit) {
        listeners.remove(cb)
    }

    fun notifyChanged() {
        val copy = synchronized(this) { listeners.toList() }
        for (cb in copy) {
            try {
                cb()
            } catch (_: Exception) {
            }
        }
    }
}

class StreamForegroundService : Service() {

    companion object {
        const val ACTION_START = "com.live24.studio.START"
        const val ACTION_STOP = "com.live24.studio.STOP"
        private const val CHANNEL_ID = "live24_stream_channel"
        private const val NOTIF_ID = 2401

        fun startStream(ctx: Context) {
            val intent = Intent(ctx, StreamForegroundService::class.java).apply { action = ACTION_START }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                ctx.startForegroundService(intent)
            } else {
                ctx.startService(intent)
            }
        }

        fun stopStream(ctx: Context) {
            val intent = Intent(ctx, StreamForegroundService::class.java).apply { action = ACTION_STOP }
            ctx.startService(intent)
        }
    }

    private val stopRequested = AtomicBoolean(false)
    private var workerThread: Thread? = null
    @Volatile private var currentSession: FFmpegSession? = null
    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        createChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            stopStreamingLoop()
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }

        val notif = buildNotification("Starting 24/7 Live Stream...")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
        } else {
            startForeground(NOTIF_ID, notif)
        }

        if (workerThread?.isAlive != true) {
            startStreamingLoop()
        }
        return START_STICKY
    }

    private fun acquireWakeLock() {
        if (wakeLock?.isHeld == true) return
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Live24Studio::StreamWakeLock").apply {
            acquire(24 * 60 * 60 * 1000L)
        }
    }

    private fun releaseWakeLock() {
        try {
            if (wakeLock?.isHeld == true) wakeLock?.release()
        } catch (_: Exception) {
        }
    }

    private fun startStreamingLoop() {
        val cfg = StreamConfigStore.load(this)
        if (cfg.videoPath.isEmpty() || !File(cfg.videoPath).exists()) {
            StreamRuntimeState.status = "ERROR"
            StreamRuntimeState.addLog("Video file missing. Pick/Upload a video first.")
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return
        }
        val activeTargets = cfg.targets.filter { it.enabled }
        if (activeTargets.isEmpty()) {
            StreamRuntimeState.status = "ERROR"
            StreamRuntimeState.addLog("No active streaming platform enabled.")
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return
        }

        acquireWakeLock()
        stopRequested.set(false)
        StreamRuntimeState.isRunning = true
        StreamRuntimeState.startTimeMs = System.currentTimeMillis()
        StreamRuntimeState.reconnects = 0
        StreamRuntimeState.status = "STARTING"
        StreamRuntimeState.notifyChanged()

        workerThread = Thread {
            while (!stopRequested.get()) {
                val latestCfg = StreamConfigStore.load(this)
                val cmd = StreamConfigStore.buildStreamCommand(latestCfg)
                StreamRuntimeState.status = "STARTING"
                StreamRuntimeState.addLog("Launching 24/7 loop stream (${latestCfg.encodingMode} mode)...")
                updateNotification("Live24: Connecting...")

                val session = FFmpegKit.executeWithArgumentsAsync(
                    cmd,
                    { /* complete callback handled by wait below */ },
                    { log ->
                        val txt = log.message?.trim() ?: ""
                        if (txt.isNotEmpty() && (txt.contains("error", true) || txt.contains("failed", true) || txt.contains("Connection", true))) {
                            StreamRuntimeState.addLog(txt)
                        }
                    },
                    { stats ->
                        StreamRuntimeState.fps = String.format(Locale.US, "%.1f", stats.videoFps)
                        StreamRuntimeState.bitrate = String.format(Locale.US, "%.0f kbps", stats.bitrate)
                        StreamRuntimeState.speed = String.format(Locale.US, "%.2fx", stats.speed)
                        if (StreamRuntimeState.status != "LIVE") {
                            StreamRuntimeState.status = "LIVE"
                            updateNotification("LIVE 24/7 Streaming Online")
                        }
                        StreamRuntimeState.notifyChanged()
                    }
                )
                currentSession = session

                while (!stopRequested.get() && session.state.name !in listOf("COMPLETED", "FAILED")) {
                    try {
                        Thread.sleep(400)
                    } catch (_: InterruptedException) {
                        break
                    }
                }

                if (stopRequested.get()) {
                    try {
                        FFmpegKit.cancel(session.sessionId)
                    } catch (_: Exception) {
                    }
                    break
                }

                val rc = session.returnCode
                StreamRuntimeState.addLog("Stream ended (${if (ReturnCode.isCancel(rc)) "cancelled" else "code ${rc?.value}"}).")
                if (!latestCfg.autoReconnect) {
                    StreamRuntimeState.status = "ERROR"
                    break
                }

                StreamRuntimeState.reconnects += 1
                StreamRuntimeState.status = "RECONNECTING"
                updateNotification("Reconnecting (#${StreamRuntimeState.reconnects})...")
                StreamRuntimeState.addLog("Auto-reconnecting in ${latestCfg.reconnectDelaySec}s...")
                try {
                    Thread.sleep((latestCfg.reconnectDelaySec.coerceAtLeast(2) * 1000L))
                } catch (_: InterruptedException) {
                    break
                }
            }

            releaseWakeLock()
            StreamRuntimeState.isRunning = false
            if (stopRequested.get()) {
                StreamRuntimeState.status = "IDLE"
            }
            StreamRuntimeState.notifyChanged()
        }.apply { start() }
    }

    private fun stopStreamingLoop() {
        stopRequested.set(true)
        currentSession?.let {
            try {
                FFmpegKit.cancel(it.sessionId)
            } catch (_: Exception) {
            }
        }
        workerThread?.interrupt()
        releaseWakeLock()
        StreamRuntimeState.isRunning = false
        StreamRuntimeState.status = "IDLE"
        StreamRuntimeState.addLog("Stream stopped.")
    }

    override fun onDestroy() {
        stopStreamingLoop()
        super.onDestroy()
    }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(CHANNEL_ID, "Live24 24/7 Stream", NotificationManager.IMPORTANCE_LOW)
            (getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager).createNotificationChannel(ch)
        }
    }

    private fun updateNotification(text: String) {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.notify(NOTIF_ID, buildNotification(text))
    }

    private fun buildNotification(text: String): Notification {
        val openIntent = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        val stopIntent = PendingIntent.getService(
            this, 1,
            Intent(this, StreamForegroundService::class.java).apply { action = ACTION_STOP },
            PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("Live24 Studio")
            .setContentText(text)
            .setSmallIcon(R.drawable.ic_live24)
            .setOngoing(true)
            .setContentIntent(openIntent)
            .addAction(0, "Stop Live", stopIntent)
            .build()
    }
}
