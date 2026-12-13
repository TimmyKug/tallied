import Constants from "expo-constants";
import { router, Stack } from "expo-router";
import { Bell, Building2, Download, FileJson, History, KeyRound, LogOut, Shapes, ShieldAlert, Users } from "lucide-react-native";
import { useState } from "react";
import { Linking, View } from "react-native";
import { useToast } from "@/components/toast";
import { Button, Card, Initials, List, Row, Screen, SectionLabel, Segmented, Select, T, ToggleRow } from "@/components/ui";
import { api, apiServer } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { confirm } from "@/lib/confirm";
import { shareText } from "@/lib/files";
import { todayIso } from "@/lib/format";
import { useMe, useMeta } from "@/lib/queries";
import { type ColourPref, type ThemePref, useTheme } from "@/lib/theme";

const sample = (locale: string | undefined, currency: string) => {
  try {
    return new Intl.NumberFormat(locale, { style: "currency", currency }).format(1234.56);
  } catch {
    return "1,234.56";
  }
};

export default function Settings() {
  const { pref, setPref, numbers, setNumbers, colours, setColours, canUseWallpaper } = useTheme();
  const { signOut, lockEnabled, setLockEnabled, server } = useAuth();
  const { data: me } = useMe();
  const { data: meta } = useMeta();
  const toast = useToast();
  const [busy, setBusy] = useState<string | null>(null);
  const currency = me?.currency ?? "EUR";

  const exportFile = async (kind: "csv" | "json") => {
    setBusy(kind);
    try {
      const path = kind === "csv" ? "/export/transactions.csv" : "/export/tallied.json";
      const text = await api<string>("GET", path, { text: true });
      await shareText(kind === "csv" ? `tallied-transactions-${todayIso()}.csv` : `tallied-${todayIso()}.json`, text, kind === "csv" ? "text/csv" : "application/json");
    } catch (e) {
      toast((e as Error).message, { tone: "neg" });
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <Stack.Screen options={{ title: "" }} />
      <Screen title="Settings">
        <Card onPress={() => router.push("/settings/profile")}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 14, padding: 16 }}>
            <Initials name={me?.name || me?.username || "?"} size={48} />
            <View style={{ flex: 1 }}>
              <T v="title">{me?.name || me?.username || "…"}</T>
              <T v="small" tone="muted" numberOfLines={1}>
                {me?.username}
                {me?.is_admin ? " · admin" : ""} · {server.replace(/^https?:\/\//, "")}
              </T>
            </View>
            <T v="small" tone="accent" weight="medium">
              Edit
            </T>
          </View>
        </Card>

        <SectionLabel>Appearance</SectionLabel>
        <Card style={{ padding: 16, gap: 14 }}>
          <View>
            <T v="label" tone="muted" style={{ marginBottom: 6 }}>
              Theme
            </T>
            <Segmented<ThemePref>
              value={pref}
              onChange={setPref}
              options={[
                { value: "system", label: "System" },
                { value: "light", label: "Light" },
                { value: "dark", label: "Dark" },
              ]}
            />
          </View>
          {canUseWallpaper && (
            <View>
              <T v="label" tone="muted" style={{ marginBottom: 6 }}>
                Colours
              </T>
              <Segmented<ColourPref>
                value={colours}
                onChange={setColours}
                options={[
                  { value: "wallpaper", label: "Wallpaper" },
                  { value: "tallied", label: "Tallied" },
                ]}
              />
            </View>
          )}
          <View>
            <T v="label" tone="muted" style={{ marginBottom: 6 }}>
              Number format
            </T>
            <Select
              value={numbers}
              onChange={(v) => setNumbers(v ?? "")}
              title="Number format"
              options={[
                { value: "", label: `Like this phone (${sample(undefined, currency)})` },
                { value: "de-DE", label: `${sample("de-DE", currency)} (German)` },
                { value: "en-IE", label: `${sample("en-IE", currency)} (English)` },
              ]}
            />
          </View>
        </Card>

        <SectionLabel>Security</SectionLabel>
        <Card>
          <ToggleRow
            title="App lock"
            subtitle="Ask for your fingerprint, face or device PIN when opening Tallied."
            value={lockEnabled}
            onValueChange={async (on) => {
              const ok = await setLockEnabled(on);
              if (!ok) toast("This device has no fingerprint, face or screen lock set up.", { tone: "neg" });
            }}
          />
        </Card>

        <SectionLabel>Manage</SectionLabel>
        <List>
          <Row icon={Building2} title="Bank connections" subtitle={meta?.fints_enabled ? "FinTS sync, read-only" : "Set up FinTS sync"} chevron onPress={() => router.push("/settings/banks")} />
          <Row icon={Shapes} title="Categories & tags" chevron onPress={() => router.push("/settings/categories")} />
          <Row icon={Bell} title="Notifications" subtitle="Push channels and alerts" chevron onPress={() => router.push("/settings/notifications")} />
          <Row icon={KeyRound} title="API & assistants" subtitle="Tokens, MCP" chevron onPress={() => router.push("/settings/tokens")} />
          <Row icon={History} title="Activity log" chevron onPress={() => router.push("/settings/activity")} />
          {me?.is_admin ? <Row icon={Users} title="Users" chevron onPress={() => router.push("/settings/users")} /> : null}
        </List>

        <SectionLabel>Your data</SectionLabel>
        <List>
          <Row icon={Download} title="Export transactions" subtitle="CSV" onPress={() => exportFile("csv")} trailing={busy === "csv" ? <T v="caption" tone="faint">…</T> : undefined} />
          <Row icon={FileJson} title="Export everything" subtitle="JSON · bank PINs and tokens are never included" onPress={() => exportFile("json")} trailing={busy === "json" ? <T v="caption" tone="faint">…</T> : undefined} />
          <Row icon={ShieldAlert} title="Start over or delete account" danger chevron onPress={() => router.push("/settings/danger")} />
        </List>

        <View style={{ marginTop: 24 }}>
          <Button
            title="Sign out"
            icon={LogOut}
            onPress={async () => {
              if (await confirm("Sign out?", "This phone forgets its access to your Tallied.", "Sign out")) signOut();
            }}
          />
        </View>
        <T v="caption" tone="faint" style={{ textAlign: "center", marginTop: 20 }} onPress={() => Linking.openURL(`${apiServer()}/api/docs`)}>
          Tallied {meta?.version ?? ""} · app {Constants.expoConfig?.version} · API docs
        </T>
      </Screen>
    </>
  );
}
