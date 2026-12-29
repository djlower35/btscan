package com.godmode.scanner

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.*
import com.chaquo.python.Python
import org.json.JSONObject
import java.util.Locale

class MainActivity : Activity() {
    private val bg = Color.parseColor("#222222")
    private val card = Color.parseColor("#2C2C2C")
    private val white = Color.parseColor("#F1F5FA")
    private val green = Color.parseColor("#00E68A")
    private val red = Color.parseColor("#FF4F70")
    private val yellow = Color.parseColor("#FFD166")
    private val blue = Color.parseColor("#20B8FF")
    private val muted = Color.parseColor("#AEB9C8")

    private var showLong = true
    private var showShort = true
    private var shown = listOf<JSONObject>()

    private lateinit var status: TextView
    private lateinit var telegramStatus: TextView
    private lateinit var progress: ProgressBar
    private lateinit var stats: TextView
    private lateinit var empty: TextView
    private lateinit var toggle: Button
    private lateinit var longButton: Button
    private lateinit var shortButton: Button

    private val adapter = object : BaseAdapter() {
        override fun getCount() = shown.size
        override fun getItem(position: Int) = shown[position]
        override fun getItemId(position: Int) = position.toLong()
        override fun getView(position: Int, convertView: View?, parent: ViewGroup): View =
            signalCard(shown[position])
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(buildLayout())
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        }
        if (savedInstanceState == null) {
            send(null)
            askBatteryExemption()
        }
    }

    override fun onResume() {
        super.onResume()
        Scanner.listener = { runOnUiThread { refresh() } }
        refresh()
    }

    override fun onPause() {
        Scanner.listener = null
        super.onPause()
    }

    private fun send(action: String?) {
        val intent = Intent(this, ScannerService::class.java).setAction(action)
        if (Build.VERSION.SDK_INT >= 26 && action != ScannerService.ACTION_STOP) {
            startForegroundService(intent)
        } else {
            startService(intent)
        }
    }

    @SuppressLint("BatteryLife")
    private fun askBatteryExemption() {
        val power = getSystemService(PowerManager::class.java)
        if (!power.isIgnoringBatteryOptimizations(packageName)) {
            try {
                startActivity(
                    Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
                        .setData(Uri.parse("package:$packageName"))
                )
            } catch (_: Exception) {
            }
        }
    }

    private fun dp(value: Int) = (value * resources.displayMetrics.density).toInt()

    private fun text(value: String, size: Float, color: Int, bold: Boolean = false) =
        TextView(this).apply {
            text = value
            textSize = size
            setTextColor(color)
            if (bold) typeface = Typeface.DEFAULT_BOLD
        }

    private fun box(color: Int) = GradientDrawable().apply {
        setColor(color)
        cornerRadius = dp(10).toFloat()
    }

    private fun button(label: String, onClick: () -> Unit) = Button(this).apply {
        text = label
        textSize = 12f
        isAllCaps = false
        setTextColor(white)
        setOnClickListener { onClick() }
    }

    private fun row(vararg views: View) = LinearLayout(this).apply {
        views.forEach { addView(it, LinearLayout.LayoutParams(0, -2, 1f)) }
    }

    private fun buildLayout(): View {
        status = text("", 13f, yellow, true)
        telegramStatus = text("", 12f, red)
        stats = text("", 12f, muted)
        progress = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal)
        empty = text("Henüz gösterilecek kurulum yok.", 14f, muted).apply {
            gravity = Gravity.CENTER
        }
        toggle = button("") { send(if (Scanner.running) ScannerService.ACTION_STOP else null) }
        longButton = button("") { showLong = !showLong; refresh() }
        shortButton = button("") { showShort = !showShort; refresh() }

        val list = ListView(this).apply {
            divider = null
            adapter = this@MainActivity.adapter
            emptyView = empty
            setOnItemClickListener { _, _, position, _ -> details(shown[position]) }
            setOnItemLongClickListener { _, _, position, _ -> copy(shown[position]); true }
        }

        return LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(bg)
            setOnApplyWindowInsetsListener { view, insets ->
                @Suppress("DEPRECATION")
                view.setPadding(
                    dp(10) + insets.systemWindowInsetLeft, insets.systemWindowInsetTop,
                    dp(10) + insets.systemWindowInsetRight, insets.systemWindowInsetBottom
                )
                insets
            }
            addView(text("GOD MODE  |  BITGET 5M", 20f, blue, true).apply {
                setPadding(0, dp(10), 0, dp(6))
            })
            addView(status)
            addView(telegramStatus)
            addView(progress, -1, -2)
            addView(stats)
            addView(row(
                toggle,
                button("Şimdi tara") { send(ScannerService.ACTION_SCAN_NOW) },
                button("Telegram") { telegramDialog() }
            ))
            addView(row(longButton, shortButton))
            addView(empty, -1, -2)
            addView(list, LinearLayout.LayoutParams(-1, 0, 1f))
        }
    }

    private fun refresh() {
        status.text = Scanner.status
        telegramStatus.text = Scanner.telegramStatus
        telegramStatus.visibility =
            if (Scanner.telegramStatus.isEmpty()) View.GONE else View.VISIBLE
        progress.max = Scanner.total.coerceAtLeast(1)
        progress.progress = Scanner.done
        toggle.text = if (Scanner.running) "Durdur" else "Başlat"
        longButton.text = if (showLong) "LONG ●" else "LONG ○"
        longButton.setTextColor(if (showLong) green else muted)
        shortButton.text = if (showShort) "SHORT ●" else "SHORT ○"
        shortButton.setTextColor(if (showShort) red else muted)

        val result = Scanner.result ?: return
        val array = result.getJSONArray("signals")
        val all = (0 until array.length()).map { array.getJSONObject(it) }
        stats.text = "Taranan ${result.getInt("total")}  •  Kurulum ${result.getInt("active")}  •  " +
            "LONG ${all.count { it.getString("direction") == "LONG" }}  •  " +
            "SHORT ${all.count { it.getString("direction") == "SHORT" }}  •  " +
            "Çok güçlü ${all.count { it.getString("strength") == "ÇOK GÜÇLÜ" }}  •  " +
            "Hata ${result.getInt("errors")}"
        shown = all.filter {
            if (it.getString("direction") == "LONG") showLong else showShort
        }
        adapter.notifyDataSetChanged()
    }

    private fun number(item: JSONObject, key: String, digits: Int) =
        String.format(Locale.US, "%.${digits}f", item.getDouble(key))

    private fun price(value: Double): String {
        val digits = if (value >= 1000) 2 else if (value >= 1) 4 else if (value >= 0.001) 6 else 8
        return String.format(Locale.US, "%.${digits}f", value)
    }

    private fun compact(value: Double) = when {
        value >= 1e9 -> String.format(Locale.US, "%.2fB", value / 1e9)
        value >= 1e6 -> String.format(Locale.US, "%.2fM", value / 1e6)
        else -> String.format(Locale.US, "%.1fK", value / 1e3)
    }

    private fun strengthColor(strength: String) = Color.parseColor(
        when (strength) {
            "ZAYIF" -> "#56616D"
            "ORTA" -> "#956B1D"
            "GÜÇLÜ" -> "#176FA8"
            else -> "#147A4B"
        }
    )

    private fun signalCard(item: JSONObject): View {
        val long = item.getString("direction") == "LONG"
        val head = LinearLayout(this).apply {
            gravity = Gravity.CENTER_VERTICAL
            addView(
                text("${item.getString("symbol")}  ${item.getString("direction")}", 16f,
                    if (long) green else red, true),
                LinearLayout.LayoutParams(0, -2, 1f)
            )
            addView(text("${item.getString("strength")} ${item.getInt("score")}", 13f, white, true)
                .apply {
                    background = box(strengthColor(item.getString("strength")))
                    setPadding(dp(8), dp(3), dp(8), dp(3))
                })
        }
        val body = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = box(card)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            addView(head)
            addView(text(
                "Fiyat ${price(item.getDouble("price"))}  •  " +
                    "200/ATR ${number(item, "wma200_distance_abs", 2)}  •  " +
                    item.getString("wma25_status"), 13f, white))
            addView(text(
                "${item.getString("cross_label")}  •  RSI ${number(item, "rsi", 1)}  •  " +
                    "ADX ${number(item, "adx", 1)}  •  Hacim ${number(item, "volume_ratio", 2)}x  •  " +
                    item.getString("first_signal"), 12f, muted))
        }
        return FrameLayout(this).apply {
            setPadding(0, dp(3), 0, dp(3))
            addView(body)
        }
    }

    private fun details(item: JSONObject) {
        val spread = if (item.isNull("spread")) "-" else number(item, "spread", 3)
        val message = listOf(
            "Yön: ${item.getString("direction")}",
            "WMA kesişim: ${item.getString("cross_label")}",
            "Durum: ${item.getString("phase")}",
            "200/ATR: ${number(item, "wma200_distance_abs", 2)}",
            "25 konum: ${item.getString("wma25_status")}",
            "Güç / skor: ${item.getString("strength")} ${item.getInt("score")}/100",
            "Smooth HA: ${item.getString("smooth_ha")}",
            "RSI: ${number(item, "rsi", 1)}",
            "MACD: ${item.getString("macd_state")}",
            "ADX: ${number(item, "adx", 1)}",
            "ATR%: ${number(item, "atr", 2)}",
            "CCI: ${number(item, "cci", 0)}",
            "Hacim x: ${number(item, "volume_ratio", 2)}",
            "Bollinger: ${item.getString("bollinger_state")}",
            "Fiyat: ${price(item.getDouble("price"))}",
            "24s hacim: ${compact(item.getDouble("volume"))}",
            "Spread %: $spread",
            "İlk sinyal: ${item.getString("first_signal")}"
        ).joinToString("\n")
        AlertDialog.Builder(this)
            .setTitle(item.getString("symbol"))
            .setMessage(message)
            .setPositiveButton("Sembolü kopyala") { _, _ -> copy(item) }
            .setNegativeButton("Kapat", null)
            .show()
    }

    private fun copy(item: JSONObject) {
        val symbol = item.getString("symbol") + ".P"
        getSystemService(ClipboardManager::class.java)
            .setPrimaryClip(ClipData.newPlainText("symbol", symbol))
        Toast.makeText(this, "$symbol kopyalandı", Toast.LENGTH_SHORT).show()
    }

    private fun telegramDialog() {
        val prefs = Scanner.prefs(this)
        fun field(hint: String, value: String, type: Int) = EditText(this).apply {
            this.hint = hint
            inputType = type
            setText(value)
        }
        val token = field("Bot Token", prefs.getString("token", "") ?: "",
            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)
        val chat = field("Chat ID", prefs.getString("chat", "") ?: "", InputType.TYPE_CLASS_TEXT)
        val score = field("Minimum puan (0-100)", prefs.getInt("score", 80).toString(),
            InputType.TYPE_CLASS_NUMBER)
        val enabled = CheckBox(this).apply {
            text = "Sinyal bildirimleri açık"
            isChecked = prefs.getBoolean("enabled", false)
        }
        val layout = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(8), dp(20), 0)
            listOf(token, chat, score, enabled).forEach { addView(it) }
        }

        fun save() {
            prefs.edit()
                .putString("token", token.text.toString().trim())
                .putString("chat", chat.text.toString().trim())
                .putInt("score", (score.text.toString().toIntOrNull() ?: 80).coerceIn(0, 100))
                .putBoolean("enabled", enabled.isChecked)
                .apply()
        }

        AlertDialog.Builder(this)
            .setTitle("Telegram")
            .setView(layout)
            .setPositiveButton("Kaydet") { _, _ -> save() }
            .setNeutralButton("Kaydet ve test et") { _, _ ->
                save()
                Thread {
                    val error = Python.getInstance().getModule("bridge").callAttr(
                        "send_test", prefs.getString("token", ""),
                        prefs.getString("chat", ""), prefs.getInt("score", 80)
                    ).toString()
                    runOnUiThread {
                        Toast.makeText(
                            this,
                            if (error.isEmpty()) "Test mesajı gönderildi" else error,
                            Toast.LENGTH_LONG
                        ).show()
                    }
                }.start()
            }
            .setNegativeButton("Vazgeç", null)
            .show()
    }
}
