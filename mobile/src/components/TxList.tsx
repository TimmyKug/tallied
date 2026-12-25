import { keepPreviousData, useInfiniteQuery, useMutation } from "@tanstack/react-query";
import { router } from "expo-router";
import { CheckCheck, Merge, Search, Tag as TagIcon, Tags, X } from "lucide-react-native";
import { type ReactElement, useMemo, useState } from "react";
import { ActivityIndicator, RefreshControl, SectionList, View } from "react-native";
import { get, post } from "@/lib/api";
import { date, netAmounts } from "@/lib/format";
import { confirm } from "@/lib/confirm";
import { useLedgerRefresh, useResolveDuplicates } from "@/lib/queries";
import { alpha, useTheme } from "@/lib/theme";
import type { Split, TxPage } from "@/lib/types";
import { CategoryPicker } from "./CategoryPicker";
import { useToast } from "./toast";
import { TxRow } from "./TxRow";
import { Button, cardStyle, Empty, ErrorState, Input, LoadingList, Money, Sheet, SheetBody, T } from "./ui";

const PAGE = 60;

type Section = { title: string; net: { currency: string; amount: number }[]; data: Split[] };

/** Infinite, day-grouped list of transactions for a search query, with bulk editing. If it is one
 *  account's list, `account` gives transfers their direction. */
export function TxList({
  q,
  params,
  header,
  showAccount = true,
  account,
  onTotals,
  emptyText,
}: {
  q: string;
  params?: Record<string, string | number>;
  header?: ReactElement;
  showAccount?: boolean;
  account?: number;
  onTotals?: (p: TxPage) => void;
  emptyText?: string;
}) {
  const { c, dark } = useTheme();
  const query = useInfiniteQuery({
    queryKey: ["transactions", "list", q, params],
    queryFn: async ({ pageParam }) => {
      const page = await get<TxPage>("/transactions", { q, limit: PAGE, offset: pageParam, ...params });
      if (pageParam === 0) onTotals?.(page);
      return page;
    },
    initialPageParam: 0,
    getNextPageParam: (last, pages) => (pages.length * PAGE < last.total ? pages.length * PAGE : undefined),
    placeholderData: keepPreviousData,
  });
  const items = useMemo(() => query.data?.pages.flatMap((p) => p.items) ?? [], [query.data]);
  const sections = useMemo<Section[]>(() => {
    const m = new Map<string, Split[]>();
    for (const s of items) m.set(s.date, [...(m.get(s.date) ?? []), s]);
    return [...m.entries()].map(([day, data]) => ({
      title: day,
      data,
      net: netAmounts(data, account),
    }));
  }, [items, account]);

  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [pulling, setPulling] = useState(false);
  const selecting = selected.size > 0;
  const toggle = (id: number) =>
    setSelected((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  const card = cardStyle(c, dark);

  return (
    <View style={{ flex: 1 }}>
      <SectionList
        sections={query.isPending ? [] : sections}
        keyExtractor={(s) => String(s.id)}
        stickySectionHeadersEnabled={false}
        keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: selecting ? 160 : 100 }}
        ListHeaderComponent={
          <>
            {header}
            {query.error && !items.length ? <ErrorState error={query.error} onRetry={() => query.refetch()} /> : null}
            {query.isPending ? <LoadingList rows={8} /> : null}
          </>
        }
        ListEmptyComponent={
          !query.isPending && !query.error ? (
            <View style={[card, { marginTop: 4 }]}>
              <Empty icon={Search} title={q ? "Nothing matches" : "No transactions yet"}>
                {emptyText ?? (q ? "Try a broader search." : "Import a statement or connect a bank to get started.")}
              </Empty>
            </View>
          ) : undefined
        }
        renderSectionHeader={({ section }) => (
          <View
            style={{
              ...card,
              borderBottomLeftRadius: 0,
              borderBottomRightRadius: 0,
              borderBottomWidth: 0,
              marginTop: 14,
              flexDirection: "row",
              alignItems: "center",
              paddingHorizontal: 16,
              paddingVertical: 9,
              backgroundColor: alpha(c.surface2, 0.6),
              shadowOpacity: 0,
              elevation: 0,
            }}
          >
            <T v="caption" weight="medium" tone="muted" style={{ flex: 1 }}>
              {date(section.title, "day")}
            </T>
            {section.net.map((n) => (
              <Money key={n.currency} value={n.amount} currency={n.currency} signed v="caption" weight="medium" tone={n.amount > 0 ? "pos" : "muted"} style={{ marginLeft: 10 }} />
            ))}
          </View>
        )}
        renderItem={({ item, index, section }) => {
          const last = index === section.data.length - 1;
          return (
            <View
              style={{
                backgroundColor: c.card,
                borderLeftWidth: card.borderWidth,
                borderRightWidth: card.borderWidth,
                borderBottomWidth: last ? card.borderWidth : 0,
                borderColor: c.border,
                borderBottomLeftRadius: last ? 20 : 0,
                borderBottomRightRadius: last ? 20 : 0,
                overflow: "hidden",
              }}
            >
              {index > 0 && <View style={{ height: card.borderWidth, backgroundColor: c.border, marginLeft: 66 }} />}
              <TxRow
                s={item}
                previous={section.data[index - 1]}
                showAccount={showAccount}
                account={account}
                selecting={selecting}
                selected={selected.has(item.id)}
                onPress={() => (selecting ? toggle(item.id) : router.push(account === undefined ? `/tx/${item.id}` : `/tx/${item.id}?account=${account}`))}
                onLongPress={() => toggle(item.id)}
              />
            </View>
          );
        }}
        onEndReachedThreshold={0.6}
        onEndReached={() => query.hasNextPage && !query.isFetchingNextPage && query.fetchNextPage()}
        ListFooterComponent={query.isFetchingNextPage ? <ActivityIndicator color={c.accent} style={{ marginVertical: 20 }} /> : undefined}
        refreshControl={
          <RefreshControl
            refreshing={pulling}
            onRefresh={async () => {
              setPulling(true);
              await query.refetch().finally(() => setPulling(false));
            }}
            tintColor={c.accent}
            colors={[c.accent]}
            progressBackgroundColor={c.card}
          />
        }
      />
      {selecting && <BulkBar ids={[...selected]} onDone={() => setSelected(new Set())} />}
    </View>
  );
}

function BulkBar({ ids, onDone }: { ids: number[]; onDone: () => void }) {
  const { c, dark } = useTheme();
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const [mode, setMode] = useState<"category" | "tag" | null>(null);
  const [tag, setTag] = useState("");
  const bulk = useMutation({
    mutationFn: (body: Record<string, unknown>) => post("/transactions/bulk", { ids, ...body }),
    onSuccess: () => {
      refresh();
      toast(`Updated ${ids.length} transaction${ids.length === 1 ? "" : "s"}`);
      setMode(null);
      setTag("");
      onDone();
    },
    onError: (e) => toast((e as Error).message, { tone: "neg" }),
  });
  const merge = useResolveDuplicates();
  const mergeBoth = async () => {
    if (!(await confirm("Merge these two?", "They become one transaction: the one with more details stays and gets the other's category, tags and notes. This can't be undone.", "Merge"))) return;
    merge.mutate(
      { path: "/duplicates/merge", body: { transactions: [ids] } },
      {
        onSuccess: () => {
          toast("Merged");
          onDone();
        },
        onError: (e) => toast((e as Error).message, { tone: "neg" }),
      },
    );
  };
  return (
    <View style={{ position: "absolute", left: 12, right: 12, bottom: 14 }}>
      <View style={[cardStyle(c, dark), { padding: 10, gap: 8, elevation: 8, shadowOpacity: 0.2, shadowRadius: 20 }]}>
        <View style={{ flexDirection: "row", alignItems: "center" }}>
          <T weight="semibold" style={{ flex: 1, paddingLeft: 6 }}>
            {ids.length} selected
          </T>
          {ids.length === 2 && <Button title="Merge" size="sm" variant="ghost" icon={Merge} loading={merge.isPending} onPress={mergeBoth} />}
          <Button title="Clear" size="sm" variant="ghost" icon={X} onPress={onDone} />
        </View>
        <View style={{ flexDirection: "row", gap: 8 }}>
          <Button title="Category" size="sm" icon={Tags} flex onPress={() => setMode("category")} />
          <Button title="Tag" size="sm" icon={TagIcon} flex onPress={() => setMode("tag")} />
          <Button title="Reviewed" size="sm" icon={CheckCheck} flex loading={bulk.isPending && !mode} onPress={() => bulk.mutate({ reviewed: true })} />
        </View>
      </View>
      <CategoryPicker
        open={mode === "category"}
        onClose={() => setMode(null)}
        value={null}
        allowNone={false}
        onPick={(p) => p && bulk.mutate(p.id ? { category_id: p.id } : { category_name: p.name })}
      />
      <Sheet open={mode === "tag"} onClose={() => setMode(null)} title="Add a tag">
        <SheetBody>
          <Input autoFocus value={tag} onChangeText={setTag} placeholder="Tag name" autoCapitalize="none" onSubmitEditing={() => tag && bulk.mutate({ add_tags: [tag.replace(/^#/, "")] })} />
          <Button title={`Tag ${ids.length}`} variant="primary" loading={bulk.isPending} disabled={!tag.trim()} onPress={() => bulk.mutate({ add_tags: [tag.replace(/^#/, "")] })} style={{ marginTop: 14 }} />
        </SheetBody>
      </Sheet>
    </View>
  );
}
