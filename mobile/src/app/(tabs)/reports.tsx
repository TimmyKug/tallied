import { useQuery } from "@tanstack/react-query";
import { router } from "expo-router";
import { ChevronRight } from "lucide-react-native";
import { useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { BalanceArea, CashFlowBars, type FlowData, MoneyFlow } from "@/components/charts";
import { CurrencyNote } from "@/components/CurrencyNote";
import { Card, CardHeader, CategoryDot, Chip, Divider, Money, PageTitle, Screen, Segmented, Skeleton, T } from "@/components/ui";
import { get } from "@/lib/api";
import { money, toNum, todayIso } from "@/lib/format";
import { useLedgerRefresh } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import type { CashFlowPoint, CategorySlice, ForecastPoint } from "@/lib/types";

function presets() {
  const t = new Date();
  const y = t.getFullYear();
  const m = t.getMonth();
  return [
    { label: "This month", start: todayIso(new Date(y, m, 1)), end: todayIso(t) },
    { label: "Last month", start: todayIso(new Date(y, m - 1, 1)), end: todayIso(new Date(y, m, 0)) },
    { label: "3 months", start: todayIso(new Date(y, m - 2, 1)), end: todayIso(t) },
    { label: "This year", start: todayIso(new Date(y, 0, 1)), end: todayIso(t) },
    { label: "12 months", start: todayIso(new Date(y, m - 11, 1)), end: todayIso(t) },
  ];
}

type Forecast = { points: ForecastPoint[]; lowest: { date: string; balance: string }; daily_variable: string; monthly_income: string };
type Payee = { account_id: number; name: string; total: string; count: number };

export default function Reports() {
  const { c } = useTheme();
  const insets = useSafeAreaInsets();
  const [ranges] = useState(presets);
  const [r, setR] = useState(ranges[4]);
  const [kind, setKind] = useState<"expense" | "income">("expense");
  const params = { start: r.start, end: r.end };
  const refresh = useLedgerRefresh();
  const flow = useQuery({ queryKey: ["insights", "cash-flow", r], queryFn: () => get<CashFlowPoint[]>("/insights/cash-flow", params) });
  const cats = useQuery({ queryKey: ["insights", "categories", r, kind], queryFn: () => get<CategorySlice[]>("/insights/categories", { ...params, kind }) });
  const sankey = useQuery({ queryKey: ["insights", "sankey", r], queryFn: () => get<FlowData>("/insights/sankey", params) });
  const payees = useQuery({ queryKey: ["insights", "payees", r], queryFn: () => get<Payee[]>("/insights/payees", { ...params, limit: 15 }) });
  const forecast = useQuery({ queryKey: ["insights", "forecast", 90], queryFn: () => get<Forecast>("/insights/forecast", { days: 90 }) });
  const netWorth = useQuery({ queryKey: ["insights", "net-worth", 24], queryFn: () => get<{ date: string; net_worth: string }[]>("/insights/net-worth", { months: 24 }) });

  const income = (flow.data ?? []).reduce((a, p) => a + toNum(p.income), 0);
  const expense = (flow.data ?? []).reduce((a, p) => a + toNum(p.expense), 0);
  const rate = income ? ((income - expense) / income) * 100 : 0;
  const maxCat = Math.max(...(cats.data ?? []).map((x) => toNum(x.total)), 1);
  const lowest = forecast.data ? toNum(forecast.data.lowest.balance) : 0;

  const onRefresh = async () => {
    refresh();
    await Promise.all([flow.refetch(), cats.refetch(), sankey.refetch(), payees.refetch(), forecast.refetch(), netWorth.refetch()]);
  };

  return (
    <View style={{ flex: 1, backgroundColor: c.bg, paddingTop: insets.top }}>
      <Screen onRefresh={onRefresh} padded>
        <PageTitle title="Reports" subtitle="Patterns, not just numbers." />
        <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ marginHorizontal: -16 }} contentContainerStyle={{ paddingHorizontal: 16, gap: 8 }}>
          {ranges.map((p) => (
            <Chip key={p.label} label={p.label} selected={r.label === p.label} onPress={() => setR(p)} />
          ))}
        </ScrollView>

        <View style={{ flexDirection: "row", gap: 10, marginTop: 16 }}>
          <Card style={{ flex: 1, padding: 14 }}>
            <T v="caption" tone="muted">
              Income
            </T>
            <Money value={income} compact v="heading" tone="pos" style={{ marginTop: 4 }} />
          </Card>
          <Card style={{ flex: 1, padding: 14 }}>
            <T v="caption" tone="muted">
              Spending
            </T>
            <Money value={expense} compact v="heading" style={{ marginTop: 4 }} />
          </Card>
          <Card style={{ flex: 1, padding: 14 }}>
            <T v="caption" tone="muted">
              Savings rate
            </T>
            <T v="heading" num tone={rate < 0 ? "neg" : "text"} style={{ marginTop: 4 }}>
              {rate.toFixed(0)}%
            </T>
          </Card>
        </View>
        <T v="caption" tone="faint" style={{ marginTop: 6, paddingHorizontal: 4 }}>
          {money(income - expense, null, { sign: true })} kept in this period
        </T>
        <CurrencyNote style={{ marginTop: 6, paddingHorizontal: 4 }} />

        <Card style={{ marginTop: 14 }}>
          <CardHeader title="Money flow" subtitle="From income to where it went" />
          <View style={{ paddingHorizontal: 14, paddingBottom: 16 }}>
            {sankey.data ? (
              sankey.data.links.length ? (
                <MoneyFlow data={sankey.data} />
              ) : (
                <T v="small" tone="muted">
                  No income or spending in this period.
                </T>
              )
            ) : (
              <Skeleton height={260} />
            )}
          </View>
        </Card>

        <Card style={{ marginTop: 14 }}>
          <CardHeader title="Cash flow" />
          <View style={{ paddingHorizontal: 10, paddingBottom: 14 }}>{flow.data ? <CashFlowBars data={flow.data} /> : <Skeleton height={220} />}</View>
        </Card>

        <Card style={{ marginTop: 14 }}>
          <View style={{ flexDirection: "row", alignItems: "center", padding: 16, paddingBottom: 10 }}>
            <T v="title" style={{ flex: 1 }}>
              By category
            </T>
            <Segmented
              value={kind}
              onChange={setKind}
              options={[
                { value: "expense", label: "Spending" },
                { value: "income", label: "Income" },
              ]}
              style={{ width: 170 }}
            />
          </View>
          <View style={{ paddingHorizontal: 16, paddingBottom: 14, gap: 4 }}>
            {!cats.data && <Skeleton height={160} />}
            {cats.data && !cats.data.length && (
              <T v="small" tone="muted">
                Nothing in this period.
              </T>
            )}
            {cats.data?.map((x) => (
              <Pressable
                key={`${x.category_id}-${x.name}`}
                onPress={() =>
                  router.push({
                    pathname: "/transactions",
                    params: { q: x.category_id ? `category:"${x.name}" after:${r.start} before:${r.end}` : `is:uncategorized after:${r.start} before:${r.end}` },
                  })
                }
                style={{ paddingVertical: 6 }}
              >
                <View style={{ flexDirection: "row", alignItems: "center", gap: 10 }}>
                  <CategoryDot size="sm" icon={x.icon} color={x.color} />
                  <T v="small" style={{ flex: 1 }} numberOfLines={1}>
                    {x.name}
                  </T>
                  <T v="caption" tone="faint" num>
                    {(x.share * 100).toFixed(0)}%
                  </T>
                  <Money value={x.total} v="small" weight="medium" style={{ minWidth: 86, textAlign: "right" }} />
                </View>
                <View style={{ marginLeft: 38, marginTop: 5, height: 5, borderRadius: 3, backgroundColor: c.surface3, overflow: "hidden" }}>
                  <View style={{ height: 5, borderRadius: 3, width: `${(toNum(x.total) / maxCat) * 100}%`, backgroundColor: x.color ?? c.faint }} />
                </View>
              </Pressable>
            ))}
          </View>
        </Card>

        <Card style={{ marginTop: 14 }}>
          <CardHeader title="Forecast" subtitle={forecast.data ? `Next 90 days · ~${money(forecast.data.daily_variable)} a day of everyday spending` : "Next 90 days"} />
          <View style={{ paddingHorizontal: 8, paddingBottom: 6 }}>
            {forecast.data ? (
              <BalanceArea id="fc" band label="Expected" data={forecast.data.points.map((p) => ({ date: p.date, value: toNum(p.balance), low: toNum(p.low), high: toNum(p.high) }))} />
            ) : (
              <Skeleton height={200} />
            )}
          </View>
          {forecast.data && (
            <T v="caption" tone={lowest < 0 ? "neg" : "muted"} style={{ paddingHorizontal: 18, paddingBottom: 16 }}>
              Lowest around {money(lowest)} · income about {money(forecast.data.monthly_income)} a month
            </T>
          )}
        </Card>

        <Card style={{ marginTop: 14 }}>
          <CardHeader title="Net worth" subtitle="Last two years" />
          <View style={{ paddingHorizontal: 8, paddingBottom: 14 }}>
            {netWorth.data ? <BalanceArea id="nw2" color="#a78bfa" label="Net worth" data={netWorth.data.map((p) => ({ date: p.date, value: toNum(p.net_worth) }))} /> : <Skeleton height={200} />}
          </View>
        </Card>

        <Card style={{ marginTop: 14 }}>
          <CardHeader title="Top payees" subtitle="Tap one to see, rename or merge it" />
          {payees.data?.map((p, i) => (
            <View key={p.account_id}>
              {i > 0 && <Divider inset={48} />}
              <Pressable onPress={() => router.push(`/payees/${p.account_id}`)} style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16, paddingVertical: 11 }}>
                <T v="small" tone="faint" num style={{ width: 20 }}>
                  {i + 1}
                </T>
                <T v="small" style={{ flex: 1 }} numberOfLines={1}>
                  {p.name}
                </T>
                <T v="caption" tone="faint">
                  {p.count}×
                </T>
                <Money value={p.total} v="small" weight="medium" />
                <ChevronRight size={16} color={c.faint} />
              </Pressable>
            </View>
          ))}
          <View style={{ height: 8 }} />
        </Card>
      </Screen>
    </View>
  );
}
