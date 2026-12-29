package com.godmode.scanner

import android.content.Context
import org.json.JSONObject

/** Servis ile ekran arasinda paylasilan durum. */
object Scanner {
    @Volatile var running = false
    @Volatile var status = "Hazır"
    @Volatile var done = 0
    @Volatile var total = 0
    @Volatile var result: JSONObject? = null
    @Volatile var telegramStatus = ""
    @Volatile var listener: (() -> Unit)? = null

    fun changed() { listener?.invoke() }

    fun prefs(context: Context) = context.getSharedPreferences("telegram", Context.MODE_PRIVATE)
}
