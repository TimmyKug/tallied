import { useQuery } from "@tanstack/react-query";
import { router } from "expo-router";
import { ArrowRight, Inbox, Plus, Sparkles, TrendingDown, TrendingUp, Upload } from "lucide-react-native";
import { useState } from "react";
import { Pressable, View } from "react-native";
import { BalanceArea, CashFlowBars, CategoryDonut, Delta } from "@/components/charts";
import { CurrencyNote } from "@/components/CurrencyNote";
import { RuleSuggestions } from "@/components/RuleSuggestions";
import { TopBar } from "@/components/TopBar";
import { TxRow } from "@/components/TxRow";
import { Badge, Card, CardHeader, CategoryDot, Dot, ErrorState, Fab, Gap, HStack, Money, Progress, Screen, Skeleton, T } from "@/components/ui";
import { get } from "@/lib/api";
import { date, money, monthsAgoIso, relDays, toNum, uiLocale } from "@/lib/format";
import { useDashboard, useLedgerRefresh, useMe } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import type { CashFlowPoint } from "@/lib/types";

function greeting() {
  const h = new Date().getHours();
  return h < 5 ? "Good night" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export default function Overview() {
  const { c } = useTheme();
  const { data: me } = useMe();
  const dash = useDashboard();
  const d = dash.data;
  const refresh = useLedgerRefresh();
  const netWorth = useQuery({
    queryKey: ["insights", "net-worth", 12],
    queryFn: () => get<{ date: string; net_worth: string }[]>("/insights/net-worth", { months: 12 }),
  });
  const flow = useQuery({
    queryKey: ["insights", "cash-flow", 6],
    queryFn: () => get<CashFlowPoint[]>("/insights/cash-flow", { start: monthsAgoIso(5) }),
  });
  const [slice, setSlice] = useState<number | null>(null);

  const onRefresh = async () => {
    refresh();
    await Promise.all([dash.refetch(), netWorth.refetch(), flow.refetch()]);
  };

  if (dash.error && !d) {
    return (
      <View style={{ flex: 1, backgroundColor: c.bg }}>
        <TopBar />
        <ErrorState error={dash.error} onRetry={() => dash.refetch()} />
      </View>
    );
  }

  if (!d) {
    return (
      <View style={{ flex: 1, backgroundColor: c.bg }}>
        <TopBar />
        <View style={{ padding: 16, gap: 14 }}>
          <Skeleton height={14} width={220} />
          <Skeleton height={60} width={260} />
          <Skeleton height={130} radius={20} />
          <Skeleton height={110} radius={20} />
          <Skeleton height={240} radius={20} />
        </View>
      </View>
    );
  }

  if (!d.accounts.length) {
    return (
      <View style={{ flex: 1, backgroundColor: c.bg }}>
        <TopBar />
        <Welcome />
      </View>
    );
  }

  const nw = netWorth.data ?? [];
  const nwMonthAgo = nw.length > 1 ? toNum(nw[nw.length - 2].net_worth) : 0;
  const nwChange = toNum(d.net_worth) - nwMonthAgo;
  const spent = toNum(d.month.expense);
  const totalCat = d.top_categories.reduce((a, x) => a + toNum(x.total), 0);
  const lowest = toNum(d.forecast.lowest.balance);
  const sel = slice !== null ? d.top_categories[slice] : null;

  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <TopBar />
      <Screen onRefresh={onRefresh}>
        {/* Hero */}
        <T v="small" tone="muted" style={{ marginTop: 6 }}>
          {greeting()}
          {me?.name ? `, ${me.name}` : ""}. Here's where you stand.
        </T>
        <T v="overline" tone="faint" style={{ marginTop: 14 }}>
          Net worth
        </T>
        <T v="hero" num adjustsFontSizeToFit numberOfLines={1} style={{ marginTop: 2 }}>
          {money(d.net_worth)}
        </T>
        {nw.length > 1 && (
          <HStack gap={6} style={{ marginTop: 6 }}>
            {nwChange >= 0 ? <TrendingUp size={16} color={c.pos} /> : <TrendingDown size={16} color={c.neg} />}
            <T v="small" weight="medium" num tone={nwChange >= 0 ? "pos" : "neg"}>
              {money(nwChange, null, { sign: true })}
            </T>
            <T v="small" tone="muted">
              since last month
            </T>
          </HStack>
        )}
        <CurrencyNote style={{ marginTop: 6 }} />
        <View style={{ marginHorizontal: -4, marginTop: 8 }}>
          {nw.length > 1 ? <BalanceArea id="nw" height={120} showAxis={false} label="Net worth" data={nw.map((p) => ({ date: p.date, value: toNum(p.net_worth) }))} /> : <View style={{ height: 24 }} />}
        </View>

        <RuleSuggestions style={{ marginTop: 12 }} />
        {d.month.uncategorised > 0 && (
          <Pressable
            onPress={() => router.push({ pathname: "/transactions", params: { q: "is:uncategorized" } })}
            style={{ flexDirection: "row", alignItems: "center", gap: 12, borderRadius: 18, borderWidth: 1, borderColor: c.accent + "4d", backgroundColor: c.accentSoft, paddingHorizontal: 16, paddingVertical: 13, marginTop: 12 }}
          >
            <Inbox size={20} color={c.accent} />
            <T v="small" style={{ flex: 1 }}>
              <T v="small" weight="semibold">
                {d.month.uncategorised}
              </T>{" "}
              transaction{d.month.uncategorised === 1 ? "" : "s"} this month need{d.month.uncategorised === 1 ? "s" : ""} a category.
            </T>
            <ArrowRight size={16} color={c.accent} />
          </Pressable>
        )}

        {/* Month at a glance */}
        <Gap h={14} />
        <View style={{ flexDirection: "row", gap: 12 }}>
          <Card style={{ flex: 1, padding: 16 }}>
            <T v="small" tone="muted">
              Spent this month
            </T>
            <Money value={spent} v="heading" style={{ marginTop: 6 }} />
            {toNum(d.month.prev_expense) > 0 && (
              <T v="caption" tone="faint" num style={{ marginTop: 4 }}>
                {Math.round((spent / toNum(d.month.prev_expense)) * 100)}% of last month's pace
              </T>
            )}
          </Card>
          <Card style={{ flex: 1, padding: 16 }}>
            <HStack>
              <T v="small" tone="muted" style={{ flex: 1 }}>
                Income
              </T>
              {toNum(d.month.income) > 0 && <Delta now={toNum(d.month.income)} before={toNum(d.month.prev_income)} />}
            </HStack>
            <Money value={d.month.income} v="heading" style={{ marginTop: 6 }} />
            <T v="caption" tone="faint" num style={{ marginTop: 4 }}>
              Last month {money(d.month.prev_income_full, null, { compact: true })}
            </T>
          </Card>
        </View>
        <Card style={{ padding: 16, marginTop: 12 }} onPress={() => router.push("/reports?tab=forecast")}>
          <HStack>
            <T v="small" tone="muted" style={{ flex: 1 }}>
              Lowest point, next 30 days
            </T>
            {lowest < 0 ? <Badge tone="neg">heads up</Badge> : <Badge tone="accent">on track</Badge>}
          </HStack>
          <Money value={lowest} v="display" tone={lowest < 0 ? "neg" : "text"} style={{ marginTop: 6 }} />
          <T v="caption" tone="faint" style={{ marginTop: 2 }}>
            around {date(d.forecast.lowest.date)} · ends near {money(d.forecast.end.balance, null, { compact: true })}
          </T>
          <T v="caption" tone="faint" style={{ marginTop: 2 }}>
            By this day last month you'd spent {money(d.month.prev_expense)} (all of it: {money(d.month.prev_expense_full)}).
          </T>
        </Card>

        {/* Where it went */}
        <Card style={{ marginTop: 12 }}>
          <CardHeader title="Where it went" subtitle="This month by category" action="Reports" onAction={() => router.push("/reports?tab=categories")} />
          {d.top_categories.length ? (
            <View style={{ paddingHorizontal: 18, paddingBottom: 18, alignItems: "center" }}>
              <CategoryDonut
                data={d.top_categories}
                size={184}
                selected={slice}
                onSelect={setSlice}
                center={
                  <>
                    <T v="caption" tone="faint" style={{ textTransform: "uppercase" }} numberOfLines={1}>
                      {sel ? sel.name : "spent"}
                    </T>
                    <Money value={sel ? sel.total : totalCat} compact v="heading" />
                  </>
                }
              />
              <View style={{ alignSelf: "stretch", marginTop: 16, gap: 4 }}>
                {d.top_categories.map((x, i) => (
                  <Pressable
                    key={`${x.name}-${i}`}
                    onPress={() => setSlice(slice === i ? null : i)}
                    style={{ flexDirection: "row", alignItems: "center", gap: 10, paddingVertical: 5, opacity: slice === null || slice === i ? 1 : 0.5 }}
                  >
                    <CategoryDot size="sm" icon={x.icon} color={x.color} />
                    <T v="small" style={{ flex: 1 }} numberOfLines={1}>
                      {x.name}
                    </T>
                    <T v="caption" tone="faint" num>
                      {Math.round(x.share * 100)}%
                    </T>
                    <Money value={x.total} v="small" tone="muted" />
                  </Pressable>
                ))}
              </View>
            </View>
          ) : (
            <T v="small" tone="muted" style={{ paddingHorizontal: 18, paddingBottom: 18 }}>
              Nothing spent yet this month.
            </T>
          )}
        </Card>

        {/* Cash flow */}
        <Card style={{ marginTop: 12 }}>
          <CardHeader title="Cash flow" subtitle="Income and spending, last 6 months" action="Reports" onAction={() => router.push("/reports")} />
          <View style={{ paddingHorizontal: 10, paddingBottom: 14 }}>{flow.data ? <CashFlowBars data={flow.data} height={200} /> : <Skeleton height={200} />}</View>
        </Card>

        {/* Budgets */}
        <Card style={{ marginTop: 12 }}>
          <CardHeader title="Budgets" action="All" onAction={() => router.push("/budgets")} />
          <View style={{ paddingHorizontal: 18, paddingBottom: 18, gap: 16 }}>
            {!d.budgets.length && (
              <T v="small" tone="muted">
                No budgets yet.{" "}
                <T v="small" tone="accent" onPress={() => router.push("/budgets")}>
                  Create one
                </T>
              </T>
            )}
            {d.budgets.map((b) => (
              <View key={b.id}>
                <HStack style={{ marginBottom: 7 }} align="baseline">
                  <T v="small" weight="medium" style={{ flex: 1 }} numberOfLines={1}>
                    {b.name}
                  </T>
                  <T v="caption" tone={toNum(b.remaining) < 0 ? "neg" : "muted"} num>
                    {money(b.remaining, b.currency)} left
                  </T>
                </HStack>
                <Progress value={b.percent} color={b.color} />
                {b.per_day_left && toNum(b.remaining) > 0 && (
                  <T v="caption" tone="faint" style={{ marginTop: 4 }}>
                    {money(b.per_day_left, b.currency)} a day until {date(b.period_end)}
                  </T>
                )}
              </View>
            ))}
          </View>
        </Card>

        {/* Coming up */}
        <Card style={{ marginTop: 12 }}>
          <CardHeader title="Coming up" subtitle="Next 14 days" action="Subscriptions" onAction={() => router.push("/subscriptions")} />
          <View style={{ paddingHorizontal: 8, paddingBottom: 10 }}>
            {!d.upcoming.length && (
              <T v="small" tone="muted" style={{ paddingHorizontal: 10, paddingBottom: 8 }}>
                Nothing scheduled.
              </T>
            )}
            {d.upcoming.slice(0, 6).map((u) => (
              <Pressable key={`${u.subscription_id}-${u.date}`} onPress={() => router.push(`/subscriptions/${u.subscription_id}`)} style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 10, paddingVertical: 8 }}>
                <View style={{ width: 40, height: 40, borderRadius: 12, backgroundColor: c.surface2, alignItems: "center", justifyContent: "center" }}>
                  <T v="caption" tone="faint" style={{ fontSize: 9, lineHeight: 11, textTransform: "uppercase" }}>
                    {new Date(`${u.date}T12:00`).toLocaleDateString(uiLocale, { month: "short" })}
                  </T>
                  <T v="small" weight="semibold" num>
                    {u.date.slice(8)}
                  </T>
                </View>
                <View style={{ flex: 1 }}>
                  <T v="small" weight="medium" numberOfLines={1}>
                    {u.name}
                  </T>
                  <T v="caption" tone="muted">
                    {relDays(u.date)}
                    {u.status === "detected" ? " · unconfirmed" : ""}
                  </T>
                </View>
                <Money value={-toNum(u.amount)} currency={u.currency} v="small" />
              </Pressable>
            ))}
          </View>
        </Card>

        {/* Accounts */}
        <Card style={{ marginTop: 12 }}>
          <CardHeader title="Accounts" action="Manage" onAction={() => router.push("/accounts")} />
          <View style={{ paddingHorizontal: 8, paddingBottom: 10 }}>
            {d.accounts.map((a) => (
              <Pressable key={a.id} onPress={() => router.push(`/accounts/${a.id}`)} style={({ pressed }) => ({ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 10, paddingVertical: 10, borderRadius: 12, backgroundColor: pressed ? c.surface2 : "transparent" })}>
                <Dot color={a.color} />
                <T v="small" style={{ flex: 1 }} numberOfLines={1}>
                  {a.name}
                </T>
                <Money value={a.balance} currency={a.currency} v="small" weight="medium" tone={toNum(a.balance) < 0 ? "neg" : "text"} />
              </Pressable>
            ))}
          </View>
        </Card>

        {/* Latest */}
        <Card style={{ marginTop: 12, overflow: "hidden" }}>
          <CardHeader title="Latest" action="All" onAction={() => router.push("/transactions")} />
          <View style={{ paddingBottom: 6 }}>
            {d.recent.map((s, i) => (
              <TxRow key={s.id} s={s} previous={d.recent[i - 1]} onPress={() => router.push(`/tx/${s.id}`)} />
            ))}
          </View>
        </Card>
        <Gap h={70} />
      </Screen>
      <Fab icon={Plus} label="New transaction" onPress={() => router.push("/tx/new")} />
    </View>
  );
}

function Welcome() {
  const { c } = useTheme();
  const tile = (Icon: typeof Upload, title: string, text: string, cta: string, to: string) => (
    <Card style={{ padding: 20 }} onPress={() => router.push(to as never)}>
      <Icon size={24} color={c.accent} />
      <T v="title" style={{ marginTop: 14 }}>
        {title}
      </T>
      <T v="small" tone="muted" style={{ marginTop: 4 }}>
        {text}
      </T>
      <HStack gap={4} style={{ marginTop: 12 }}>
        <T v="small" tone="accent" weight="medium">
          {cta}
        </T>
        <ArrowRight size={15} color={c.accent} />
      </HStack>
    </Card>
  );
  return (
    <Screen>
      <T v="display" style={{ fontSize: 42, lineHeight: 46, marginTop: 12 }}>
        Let's get your money in one place.
      </T>
      <T tone="muted" style={{ marginTop: 10, marginBottom: 22 }}>
        Bring in your history once, and Tallied keeps it categorised, budgeted and forecast from then on.
      </T>
      <View style={{ gap: 12 }}>
        {tile(Upload, "Import a statement", "CSV, Excel, camt.053 or MT940 from any bank. We figure out the columns.", "Start", "/import")}
        {tile(Sparkles, "Connect your bank", "Pick your bank and log in once: read-only, synced a few times a day.", "Connect", "/settings/banks")}
        {tile(Plus, "Start fresh", "Add an account by hand and enter what you spend.", "Add an account", "/accounts")}
      </View>
    </Screen>
  );
}
