import { Fingerprint } from "lucide-react-native";
import { useEffect } from "react";
import { View } from "react-native";
import { LogoMark } from "@/components/Logo";
import { Button, T } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useTheme } from "@/lib/theme";

export default function Lock() {
  const { c } = useTheme();
  const { unlock, signOut } = useAuth();
  useEffect(() => {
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
