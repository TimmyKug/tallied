import { type Href, router, Stack } from "expo-router";
import { BellOff, CheckCheck } from "lucide-react-native";
import { FlatList, Pressable, RefreshControl, View } from "react-native";
import { Divider, Empty, ErrorState, IconButton, LoadingList, T } from "@/components/ui";
import { timeAgo } from "@/lib/format";
import { appRoute } from "@/lib/links";
import { useEvents, useMarkEventsRead } from "@/lib/queries";
import { useTheme } from "@/lib/theme";

export default function Notifications() {
  const { c } = useTheme();
  const events = useEvents();
  const markRead = useMarkEventsRead();
  const unread = events.data?.filter((e) => !e.read_at).length ?? 0;
  return (
    <>
      <Stack.Screen options={{ headerRight: unread ? () => <IconButton icon={CheckCheck} label="Mark all read" tone="accent" onPress={() => markRead.mutate(undefined)} /> : undefined }} />
      <FlatList
        style={{ flex: 1, backgroundColor: c.bg }}
        contentContainerStyle={{ paddingBottom: 40, flexGrow: 1 }}
        data={events.data ?? []}
        keyExtractor={(e) => String(e.id)}
        refreshControl={<RefreshControl refreshing={events.isRefetching} onRefresh={() => void events.refetch()} tintColor={c.accent} />}
        ListEmptyComponent={
          events.isPending ? (
            <View style={{ padding: 16 }}>
              <LoadingList rows={5} />
            </View>
          ) : events.error ? (
            <ErrorState error={events.error} onRetry={() => events.refetch()} />
          ) : (
            <Empty icon={BellOff} title="All quiet">
              Large transactions, budget warnings, upcoming subscriptions and bank approvals show up here.
            </Empty>
          )
        }
        ItemSeparatorComponent={() => <Divider inset={36} />}
        renderItem={({ item: e }) => (
          <Pressable
            onPress={() => {
              if (!e.read_at) markRead.mutate([e.id]);
              const to = appRoute(e.link);
              if (to) router.push(to as Href);
            }}
            style={({ pressed }) => ({ flexDirection: "row", gap: 12, paddingHorizontal: 16, paddingVertical: 14, backgroundColor: pressed ? c.surface2 : !e.read_at ? c.surface : "transparent" })}
          >
            <View style={{ width: 8, height: 8, borderRadius: 4, marginTop: 7, backgroundColor: e.read_at ? "transparent" : c.accent }} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <T weight={e.read_at ? undefined : "semibold"}>{e.title}</T>
              {e.body ? (
                <T v="small" tone="muted" style={{ marginTop: 2 }}>
                  {e.body}
                </T>
              ) : null}
              <T v="caption" tone="faint" style={{ marginTop: 4 }}>
                {timeAgo(e.created_at)}
              </T>
            </View>
          </Pressable>
        )}
      />
    </>
  );
}
