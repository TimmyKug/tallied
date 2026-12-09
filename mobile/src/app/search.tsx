import { type Href, router, Stack } from "expo-router";
import { ArrowUpRight, Search as SearchIcon, Wallet } from "lucide-react-native";
import { useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import { Card, Divider, SearchInput, T } from "@/components/ui";
import { isOwn } from "@/lib/format";
import { PAGES } from "@/lib/links";
import { useAccounts } from "@/lib/queries";
import { useTheme } from "@/lib/theme";

const HINTS = ["payee:bakery", "amount>50", "after:2026-01-01", "category:groceries", "is:uncategorized", "tag:holiday"];

type Item = { label: string; to: string; kind: "Search" | "Account" | "Go to" };

export default function Search() {
  const { c } = useTheme();
  const [q, setQ] = useState("");
  const { data: accounts } = useAccounts();
  const needle = q.trim().toLowerCase();
  const items: Item[] = [
    ...(needle ? [{ label: `Transactions matching “${q.trim()}”`, to: `/transactions?q=${encodeURIComponent(q.trim())}`, kind: "Search" as const }] : []),
    ...(accounts ?? []).filter((a) => isOwn(a.type) && needle && a.name.toLowerCase().includes(needle)).map((a) => ({ label: a.name, to: `/accounts/${a.id}`, kind: "Account" as const })),
    ...PAGES.filter(([l]) => !needle || l.toLowerCase().includes(needle)).map(([label, to]) => ({ label, to, kind: "Go to" as const })),
  ];
  const go = (to: string) => {
    router.back();
    router.push(to as Href);
  };
  return (
    <>
      <Stack.Screen options={{ title: "Search" }} />
      <ScrollView style={{ flex: 1, backgroundColor: c.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 40 }} keyboardShouldPersistTaps="handled">
        <SearchInput value={q} onChangeText={setQ} placeholder="Search or jump to…" autoFocus onSubmitEditing={() => items[0] && go(items[0].to)} />
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 12, alignItems: "center" }}>
          <T v="caption" tone="faint">
            Try
          </T>
          {HINTS.map((h) => (
            <Pressable key={h} onPress={() => setQ(h)} style={{ backgroundColor: c.surface2, borderRadius: 8, paddingHorizontal: 8, paddingVertical: 4 }}>
              <T v="caption" tone="muted" style={{ fontFamily: "monospace" }}>
                {h}
              </T>
            </Pressable>
          ))}
        </View>
        <Card style={{ marginTop: 16 }}>
          {items.map((it, i) => {
            const Icon = it.kind === "Search" ? SearchIcon : it.kind === "Account" ? Wallet : ArrowUpRight;
            return (
              <View key={it.kind + it.to}>
                {i > 0 && <Divider inset={52} />}
                <Pressable onPress={() => go(it.to)} style={({ pressed }) => ({ flexDirection: "row", alignItems: "center", gap: 14, paddingHorizontal: 16, paddingVertical: 13, backgroundColor: pressed ? c.surface2 : "transparent" })}>
                  <Icon size={18} color={it.kind === "Search" ? c.accent : c.muted} />
                  <T style={{ flex: 1 }} numberOfLines={1} weight={it.kind === "Search" ? "medium" : undefined}>
                    {it.label}
                  </T>
                  <T v="caption" tone="faint">
                    {it.kind}
                  </T>
                </Pressable>
              </View>
            );
          })}
          {!items.length && (
            <T v="small" tone="muted" style={{ padding: 16 }}>
              Nothing found.
            </T>
          )}
        </Card>
      </ScrollView>
    </>
  );
}
