import { requireOptionalNativeModule } from "expo";

const native = requireOptionalNativeModule<{ accent(): string | null }>("SystemColors");

/** The phone's wallpaper colour (Android 12+), or null where there is none (older Android, iOS, web). */
export function systemAccent(): string | null {
  try {
    return native?.accent() ?? null;
  } catch {
    return null;
  }
}
