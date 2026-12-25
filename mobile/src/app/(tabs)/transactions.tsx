import { router, useLocalSearchParams } from "expo-router";
import { CircleHelp, Download, Plus } from "lucide-react-native";
import { useEffect, useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { DuplicatesBanner } from "@/components/DuplicatesBanner";
import { useToast } from "@/components/toast";
import { TxList } from "@/components/TxList";
import { Chip, IconButton, Money, PageTitle, SearchInput, Sheet, T } from "@/components/ui";
import { api } from "@/lib/api";
import { count, searchedAccount, todayIso } from "@/lib/format";
import { shareText } from "@/lib/files";
import { useAccounts } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import type { TxPage } from "@/lib/types";

const CHIPS = [
  { label: "All", q: "" },
  { label: "Needs a category", q: "is:uncategorized -type:transfer" },
  { label: "Spending", q: "type:withdrawal" },
  { label: "Income", q: "type:deposit" },
  { label: "Transfers", q: "type:transfer" },
  { label: "From a file", q: "origin:file" },
  { label: "From a connection", q: "origin:connection" },
  { label: "Pending", q: "is:pending" },
  { label: "Not reviewed", q: "-is:reviewed" },
];

const HELP: [string, string][] = [
  ["coffee", "Payee, description or notes contain “coffee”"],
  ["payee:rewe", "Counterparty name contains “rewe”"],
  ["category:groceries", "In this category (or its subcategories)"],
  ["tag:holiday", "Has the tag"],
  ["account:everyday", "Touches this account"],
  ["amount>50  amount<=10", "Compare amounts"],
  ["after:2026-01-01  before:2026-02-01", "Date range (also date:2026-03)"],
  ["type:withdrawal|deposit|transfer", "Kind of transaction"],
  ["is:uncategorized  is:pending  is:reviewed  is:split  is:refund  is:refunded  is:linked", "Flags"],
  ["has:notes  has:tags", "Has notes or tags"],
  ["origin:connection  origin:file  origin:manual", "Synced, imported from a file, or neither"],
  ["origin:finanzguru", "From this kind of source, or a file or connection with this name"],
  ["-payee:paypal", "Prefix any filter with - to exclude"],
];

function useDebounced<T>(value: T, ms = 300) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export default function Transactions() {
  const { c } = useTheme();
  const insets = useSafeAreaInsets();
  const toast = useToast();
  const params = useLocalSearchParams<{ q?: string }>();
  const [draft, setDraft] = useState(params.q ?? "");
  const [lastParam, setLastParam] = useState(params.q);
  // A link with ?q= (from the overview, a notification) replaces the search.
  if (params.q !== lastParam) {
    setLastParam(params.q);
    setDraft(params.q ?? "");
  }
  const q = useDebounced(draft.trim());
  const { data: accounts } = useAccounts();
  // One account's bookings: totals, transfers and their signs are seen from its side.
  const account = searchedAccount(q, accounts);
  const [totals, setTotals] = useState<TxPage | null>(null);
  const [help, setHelp] = useState(false);
  const [exporting, setExporting] = useState(false);

  const exportCsv = async () => {
    setExporting(true);
    try {
      const csv = await api<string>("GET", "/export/transactions.csv", { params: { q }, text: true });
      await shareText(`tallied-transactions-${todayIso()}.csv`, csv, "text/csv");
    } catch (e) {
      toast((e as Error).message, { tone: "neg" });
    } finally {
      setExporting(false);
    }
  };

  const header = (
    <View>
      <PageTitle
        title="Transactions"
        subtitle={totals ? `${count(totals.transactions)} transactions` : " "}
        actions={
          <>
            <IconButton icon={Download} label={exporting ? "Exporting…" : "Export as CSV"} onPress={exportCsv} />
            <IconButton icon={Plus} label="New transaction" tone="accent" filled onPress={() => router.push("/tx/new")} />
          </>
        }
      />
      <DuplicatesBanner />
      <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
        <View style={{ flex: 1 }}>
          <SearchInput value={draft} onChangeText={setDraft} placeholder="Payee, words, category:…, amount>20" />
        </View>
        <IconButton icon={CircleHelp} label="Search help" onPress={() => setHelp(true)} />
      </View>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginHorizontal: -16, marginTop: 12 }} contentContainerStyle={{ paddingHorizontal: 16, gap: 8 }}>
        {CHIPS.map((x) => (
          <Chip key={x.label} label={x.label} selected={q === x.q} onPress={() => setDraft(x.q)} />
        ))}
      </ScrollView>
      {totals && q ? (
        <View style={{ flexDirection: "row", flexWrap: "wrap", columnGap: 16, marginTop: 10, paddingHorizontal: 4 }}>
          <T v="small" tone="muted">
            In <Money value={totals.sum_in} currency={totals.currency} v="small" weight="medium" tone="pos" />
          </T>
          <T v="small" tone="muted">
            Out <Money value={totals.sum_out} currency={totals.currency} v="small" weight="medium" tone="neg" />
          </T>
          {!!totals.unconverted?.length && (
            <T v="small" tone="warn">
              Without {totals.unconverted.join(", ")}: no exchange rate
            </T>
          )}
        </View>
      ) : null}
    </View>
  );

  return (
    <View style={{ flex: 1, backgroundColor: c.bg, paddingTop: insets.top }}>
      <TxList q={q} account={account} params={account === undefined ? undefined : { account_id: account }} header={header} onTotals={setTotals} />
      <Sheet open={help} onClose={() => setHelp(false)} title="Search like a pro" fill>
        <ScrollView contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 20 }}>
          <T v="small" tone="muted" style={{ marginBottom: 10 }}>
            Combine any of these; all must match. Tap one to use it.
          </T>
          {HELP.map(([ex, what]) => (
            <Pressable
              key={ex}
              onPress={() => {
                setDraft(ex.split("  ")[0]);
                setHelp(false);
              }}
              style={{ paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: c.border, gap: 4 }}
            >
              <T v="small" tone="accent" style={{ fontFamily: "monospace" }}>
                {ex}
              </T>
              <T v="small" tone="muted">
                {what}
              </T>
            </Pressable>
          ))}
        </ScrollView>
      </Sheet>
    </View>
  );
}
