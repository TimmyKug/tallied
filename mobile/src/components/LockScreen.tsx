// The lock screen: a route when the app starts locked, and a cover over the open screens when
// it locks again after a while in the background, so unlocking returns to where you were.

import { Fingerprint } from "lucide-react-native";
import { useEffect } from "react";
import { BackHandler, Keyboard, Modal, Platform, View } from "react-native";
import { FullWindowOverlay } from "react-native-screens";
import { LogoMark } from "@/components/Logo";
import { Button, T } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useTheme } from "@/lib/theme";

export function LockScreen() {
  const { c } = useTheme();
  const { unlock, signOut } = useAuth();
  useEffect(() => {
    Keyboard.dismiss();
    unlock();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <View style={{ flex: 1, backgroundColor: c.bg, alignItems: "center", justifyContent: "center", padding: 24, gap: 14 }}>
      <LogoMark size={64} />
      <T v="display" style={{ marginTop: 8 }}>
        Locked
      </T>
      <T tone="muted" center>
        Unlock to see your finances.
      </T>
      <Button title="Unlock" variant="primary" size="lg" icon={Fingerprint} onPress={unlock} style={{ marginTop: 12, minWidth: 200 }} />
      <Button title="Sign out" variant="ghost" onPress={signOut} />
    </View>
  );
}

/** Covers everything, including open sheets and modal screens, without unmounting them. */
export function LockCover() {
  // iOS can't present a modal over one that is already open; a window overlay sits above all.
  if (Platform.OS === "ios") {
    return (
      <FullWindowOverlay unstable_accessibilityContainerViewIsModal>
        <LockScreen />
      </FullWindowOverlay>
    );
  }
  // Back leaves the app; it must not uncover the screens below.
  return (
    <Modal visible animationType="none" onRequestClose={() => BackHandler.exitApp()} statusBarTranslucent navigationBarTranslucent>
      <LockScreen />
    </Modal>
  );
}
