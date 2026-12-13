// Material 3 confirmation dialog for `confirm()` (Android, web). iOS keeps its native alert.

import { type ReactNode, useEffect, useState } from "react";
import { Modal, Pressable, Text, View } from "react-native";
import { type ConfirmRequest, setConfirmHost } from "@/lib/confirm";
import { alpha, type as typeScale, useTheme } from "@/lib/theme";

export function DialogHost({ children }: { children: ReactNode }) {
  const { c } = useTheme();
  const [req, setReq] = useState<ConfirmRequest | null>(null);
  useEffect(() => {
    setConfirmHost(setReq);
    return () => setConfirmHost(null);
  }, []);
  const done = (ok: boolean) => {
    req?.resolve(ok);
    setReq(null);
  };
  const action = (label: string, color: string, ok: boolean) => (
    <Pressable
      accessibilityRole="button"
      onPress={() => done(ok)}
      android_ripple={{ color: alpha(color, 0.12) }}
      style={{ height: 40, paddingHorizontal: 12, borderRadius: 20, justifyContent: "center", overflow: "hidden" }}
    >
      <Text style={[typeScale.labelLarge, { color }]}>{label}</Text>
    </Pressable>
  );
  return (
    <>
      {children}
      <Modal visible={!!req} transparent animationType="fade" onRequestClose={() => done(false)} statusBarTranslucent navigationBarTranslucent>
        <View style={{ flex: 1, alignItems: "center", justifyContent: "center", padding: 24 }}>
          <Pressable style={{ position: "absolute", inset: 0, backgroundColor: c.overlay }} onPress={() => done(false)} accessibilityLabel="Cancel" />
          {req && (
            <View accessibilityRole="alert" style={{ width: "100%", minWidth: 280, maxWidth: 560, backgroundColor: c.surfaceContainerHigh, borderRadius: 28, padding: 24 }}>
              <Text style={[typeScale.headlineSmall, { color: c.text }]}>{req.title}</Text>
              {req.message ? <Text style={[typeScale.bodyMedium, { color: c.muted, marginTop: 16 }]}>{req.message}</Text> : null}
              <View style={{ flexDirection: "row", justifyContent: "flex-end", gap: 8, marginTop: 24, marginRight: -12, marginBottom: -8 }}>
                {action("Cancel", c.primary, false)}
                {action(req.confirmLabel, req.destructive ? c.error : c.primary, true)}
              </View>
            </View>
          )}
        </View>
      </Modal>
    </>
  );
}
