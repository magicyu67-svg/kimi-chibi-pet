package com.kimi.desktoppet.bridge

import android.app.Application
import android.content.Context
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.os.LocaleListCompat

class LiveLinkApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        AppLocale.apply(this)
    }
}

object AppLocale {
    private const val PREFS = "app_settings"
    private const val LANGUAGE = "language"

    fun language(context: Context): String =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(LANGUAGE, "zh-CN") ?: "zh-CN"

    fun apply(context: Context) {
        AppCompatDelegate.setApplicationLocales(
            LocaleListCompat.forLanguageTags(language(context)),
        )
    }

    fun toggle(context: Context) {
        val next = if (language(context) == "zh-CN") "en" else "zh-CN"
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .edit()
            .putString(LANGUAGE, next)
            .apply()
        apply(context)
    }
}
