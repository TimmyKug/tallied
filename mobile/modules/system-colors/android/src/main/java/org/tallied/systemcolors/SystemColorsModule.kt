package org.tallied.systemcolors

import android.os.Build
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

/** Android 12+ derives the system's colours (Material You) from the wallpaper. */
class SystemColorsModule : Module() {
  override fun definition() = ModuleDefinition {
    Name("SystemColors")

    // Mid tone of the system's primary palette as #rrggbb, or null before Android 12.
    // The app builds its colour scheme from it, as the system does.
    Function("accent") {
      if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return@Function null
      val context = appContext.reactContext ?: return@Function null
      val argb = context.getColor(android.R.color.system_accent1_500)
      String.format("#%06x", argb and 0xffffff)
    }
  }
}
