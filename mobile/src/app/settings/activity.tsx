import { useQuery } from "@tanstack/react-query";
import { Stack } from "expo-router";
import { FlatList, RefreshControl, View } from "react-native";
import { Divider, ErrorState, LoadingList, PageTitle, T } from "@/components/ui";
import { get } from "@/lib/api";
import { date, relDays } from "@/lib/format";
import { useTheme } from "@/lib/theme";

const VERB: Record<string, string> = { create: "created", update: "updated", delete: "deleted", import: "imported", undo_import: "undid import", merge: "merged" };
type AuditItem = { id: number; actor: string; action: string; object_type: string; object_id: number | null; after: Record<string, unknown> | null; created_at: string };

export default function Activity() {
  const { c } = useTheme();
  const log = useQuery({ queryKey: ["audit"], queryFn: () => get<AuditItem[]>("/audit", { limit: 200 }) });
  return (
    <>
      <Stack.Screen options={{ title: "" }} />
      <FlatList
        style={{ flex: 1, backgroundColor: c.bg }}
        contentContainerStyle={{ paddingBottom: 40 }}
        data={log.data ?? []}
        keyExtractor={(e) => String(e.id)}
        refreshControl={<RefreshControl refreshing={log.isRefetching} onRefresh={() => void log.refetch()} tintColor={c.accent} />}
        ListHeaderComponent={
          <View style={{ paddingHorizontal: 16 }}>
            <PageTitle title="Activity log" subtitle="Every change, by you, your rules and your tokens." />
            {log.isPending && <LoadingList rows={6} />}
            {log.error && <ErrorState error={log.error} onRetry={() => log.refetch()} />}
          </View>
        }
        ItemSeparatorComponent={() => <Divider inset={16} />}
        renderItem={({ item: e }) => (
          <View style={{ paddingHorizontal: 16, paddingVertical: 10, flexDirection: "row", gap: 12 }}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <T v="small">
                <T v="small" weight="medium">
                  {e.actor === "user" ? "You" : e.actor.replace("token:", "")}
                </T>{" "}
                <T v="small" tone="muted">
                  {VERB[e.action] ?? e.action} {e.object_type.replace("_", " ")}
                  {e.object_id ? ` #${e.object_id}` : ""}
                </T>
              </T>
              {e.after && (
                <T v="caption" tone="faint" numberOfLines={1} style={{ fontFamily: "monospace", marginTop: 2 }}>
                  {JSON.stringify(e.after)}
                </T>
              )}
            </View>
            <View style={{ alignItems: "flex-end" }}>
              <T v="caption" tone="faint">
                {relDays(e.created_at.slice(0, 10))}
              </T>
              <T v="caption" tone="faint">
                {date(e.created_at)}
              </T>
            </View>
          </View>
        )}
      />
    </>
  );
}
