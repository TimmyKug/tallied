// Shown instead of a screen that threw while rendering, so one bug can't lock the user out of
// the app. Deliberately uses only plain React Native: the providers above may be what broke.
import type { ErrorBoundaryProps } from "expo-router";
import { reloadAppAsync } from "expo";
import { useState } from "react";
import { Pressable, ScrollView, Text, useColorScheme } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { setSecret } from "@/lib/storage";

export function Crash({ error, retry }: ErrorBoundaryProps) {
  const dark = useColorScheme() === "dark";
  const [details, setDetails] = useState(false);
  const fg = dark ? "#f5f0e6" : "#191c22";
  const muted = dark ? "#9aa1ad" : "#5d6470";
  const btn = (label: string, onPress: () => void, primary?: boolean) => (
    <Pressable
      onPress={onPress}
      style={({ pressed }) => ({ height: 48, borderRadius: 14, alignItems: "center", justifyContent: "center", backgroundColor: primary ? "#0d9488" : dark ? "#1d2129" : "#ebe6dc", opacity: pressed ? 0.8 : 1 })}
    >
      <Text style={{ color: primary ? "#fff" : fg, fontSize: 16, fontWeight: "600" }}>{label}</Text>
    </Pressable>
  );
  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: dark ? "#0b0e13" : "#f6f3ec" }}>
      <ScrollView contentContainerStyle={{ padding: 24, gap: 14, flexGrow: 1, justifyContent: "center" }}>
        <Text style={{ color: fg, fontSize: 28, fontWeight: "600" }}>Something went wrong</Text>
        <Text style={{ color: muted, fontSize: 15, lineHeight: 22 }}>
          This screen hit a bug. Your data on the server is fine. Try again, or sign out and back in. If it keeps happening, please report it with the details below.
        </Text>
        {btn("Try again", retry, true)}
        {btn("Restart the app", () => reloadAppAsync().catch(retry))}
        {btn("Sign out", async () => {
          await setSecret("token", null);
          await setSecret("tokenId", null);
          reloadAppAsync().catch(retry);
        })}
        <Pressable onPress={() => setDetails(!details)}>
          <Text style={{ color: muted, fontSize: 13, textDecorationLine: "underline" }}>{details ? "Hide details" : "Show details"}</Text>
        </Pressable>
        {details && (
          <Text selectable style={{ color: muted, fontSize: 12, fontFamily: "monospace" }}>
            {String(error?.message ?? error)}
            {"\n\n"}
            {error?.stack?.split("\n").slice(0, 12).join("\n")}
          </Text>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}
