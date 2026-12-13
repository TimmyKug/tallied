import { Alert, Platform } from "react-native";

export type ConfirmRequest = { title: string; message: string; confirmLabel: string; destructive: boolean; resolve: (ok: boolean) => void };

// The app's Material dialog (components/dialog.tsx) registers itself here.
let host: ((req: ConfirmRequest) => void) | null = null;
export function setConfirmHost(h: typeof host) {
  host = h;
}

/** Ask before doing something destructive. Resolves true when confirmed. */
export function confirm(title: string, message = "", confirmLabel = "Delete", destructive = true): Promise<boolean> {
  if (Platform.OS !== "ios" && host) {
    const show = host;
    return new Promise((resolve) => show({ title, message, confirmLabel, destructive, resolve }));
  }
  if (Platform.OS === "web") return Promise.resolve(globalThis.confirm?.(`${title}\n\n${message}`) ?? true);
  return new Promise((resolve) =>
    Alert.alert(title, message || undefined, [
      { text: "Cancel", style: "cancel", onPress: () => resolve(false) },
      { text: confirmLabel, style: destructive ? "destructive" : "default", onPress: () => resolve(true) },
    ], { cancelable: true, onDismiss: () => resolve(false) }),
  );
}
