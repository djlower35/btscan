package com.godmode.scanner

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import com.chaquo.python.Python
import org.json.JSONObject
import java.util.concurrent.Semaphore
import java.util.concurrent.TimeUnit

class ScannerService : Service() {

    /** Python tarafindan cagrilir. */
    inner class Progress {
        fun onProgress(done: Int, total: Int, found: Int, errors: Int) {
            Scanner.done = done
            Scanner.total = total
            Scanner.status = "$done / $total coin  •  Kurulum: $found  •  Hata: $errors"
            Scanner.changed()
        }
    }

    private val wake = Semaphore(0)
    @Volatile private var active = false
    private var worker: Thread? = null
    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            shutdown()
            stopSelf()
            return START_NOT_STICKY
        }
        goForeground("5 dakikalık tarama çalışıyor")
        active = true
        Scanner.running = true
        if (worker?.isAlive != true) {
            val power = getSystemService(PowerManager::class.java)
            wakeLock = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "godmode:scan")
                .apply { acquire() }
            worker = Thread { loop() }.also { it.start() }
        } else if (intent?.action == ACTION_SCAN_NOW) {
            wake.release()
        }
        Scanner.changed()
        return START_STICKY
    }

    private fun loop() {
        val folder = filesDir.absolutePath
        while (active) {
            wake.drainPermits()
            try {
                val bridge = Python.getInstance().getModule("bridge")
                Scanner.status = "Bitget bağlantısı kuruluyor..."
                Scanner.done = 0
                Scanner.total = 0
                Scanner.changed()

                val output = JSONObject(bridge.callAttr("scan", folder, Progress()).toString())
                if (!active) break
                if (output.isNull("error")) {
                    Scanner.result = output
                    Scanner.status = "Tarama tamamlandı  •  ${output.getString("time")}"
                    goForeground(
                        "Son tarama ${output.getString("time")}  •  " +
                            "${output.getInt("active")} aktif kurulum"
                    )
                } else {
                    Scanner.status = "HATA: ${output.getString("error")}"
                }
                Scanner.done = 0
                Scanner.total = 0
                Scanner.changed()

                val prefs = Scanner.prefs(this)
                if (prefs.getBoolean("enabled", false)) {
                    val error = bridge.callAttr(
                        "send_pending", folder,
                        prefs.getString("token", ""), prefs.getString("chat", ""),
                        prefs.getInt("score", 80)
                    ).toString()
                    Scanner.telegramStatus = if (error.isEmpty()) "" else "Telegram: $error"
                    Scanner.changed()
                }
            } catch (e: Exception) {
                Scanner.status = "HATA: ${e.message}"
                Scanner.changed()
            }
            wake.tryAcquire(SCAN_INTERVAL_SECONDS, TimeUnit.SECONDS)
        }
    }

    private fun goForeground(text: String) {
        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, "Tarama", NotificationManager.IMPORTANCE_LOW)
            )
        }
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE
        )
        val stop = PendingIntent.getService(
            this, 1, Intent(this, ScannerService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE
        )
        @Suppress("DEPRECATION")
        val builder = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL)
        else Notification.Builder(this)
        @Suppress("DEPRECATION")
        val notification = builder
            .setSmallIcon(R.drawable.ic_stat)
            .setContentTitle("GOD MODE")
            .setContentText(text)
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .addAction(0, "DURDUR", stop)
            .build()
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(1, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(1, notification)
        }
    }

    private fun shutdown() {
        active = false
        Scanner.running = false
        Scanner.status = "Tarama durduruldu"
        Scanner.done = 0
        Scanner.total = 0
        wake.release()
        wakeLock?.let { if (it.isHeld) it.release() }
        wakeLock = null
        Scanner.changed()
    }

    override fun onDestroy() {
        if (active) shutdown()
        super.onDestroy()
    }

    companion object {
        const val ACTION_STOP = "stop"
        const val ACTION_SCAN_NOW = "scan_now"
        private const val CHANNEL = "scan"
        private const val SCAN_INTERVAL_SECONDS = 60L
    }
}
