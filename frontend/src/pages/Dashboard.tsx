import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CalendarClock, Inbox, Sparkles, TrendingDown, TrendingUp, Upload } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { BalanceArea, CashFlowBars, CategoryDonut, Delta } from "@/components/charts";
import { CurrencyNote } from "@/components/CurrencyNote";
import { RuleSuggestions } from "@/components/RuleSuggestions";
import { TxRow } from "@/components/TxRow";
import { TxSheet } from "@/components/TxSheet";
import { Badge, Card, CardHeader, CategoryDot, Empty, Money, Progress, Skeleton } from "@/components/ui";
import { get } from "@/lib/api";
import { cx, date, money, relDays, toNum, uiLocale } from "@/lib/format";
import { useDashboard, useMe } from "@/lib/queries";
import type { CashFlowPoint } from "@/lib/types";

function greeting() {
  const h = new Date().getHours();
  return h < 5 ? "Good night" : h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

function monthsAgoIso(n: number) {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - n);
  return d.toLocaleDateString("sv-SE");
}

export default function Dashboard() {
  const { data: me } = useMe();
  const { data: d, isPending } = useDashboard();
  const netWorth = useQuery({
    queryKey: ["insights", "net-worth", 12],
    queryFn: () => get<{ date: string; net_worth: string }[]>("/insights/net-worth", { months: 12 }),
  });
  const flow = useQuery({
    queryKey: ["insights", "cash-flow", 12],
    queryFn: () => get<CashFlowPoint[]>("/insights/cash-flow", { start: monthsAgoIso(11) }),
  });
  const [open, setOpen] = useState<number | null>(null);

  if (isPending || !d) return <DashboardSkeleton />;
  if (!d.accounts.length) return <Welcome />;

  const nw = netWorth.data ?? [];
  const nwMonthAgo = nw.length > 1 ? toNum(nw[nw.length - 2].net_worth) : 0;
  const nwChange = toNum(d.net_worth) - nwMonthAgo;
  const spent = toNum(d.month.expense);
  const totalCat = d.top_categories.reduce((a, c) => a + toNum(c.total), 0);
  const lowest = toNum(d.forecast.lowest.balance);

  return (
    <div className="space-y-6">
      {/* Hero */}
      <section className="animate-in grid gap-6 lg:grid-cols-[1fr_1.4fr] lg:items-end">
        <div>
          <p className="text-sm text-muted">
            {greeting()}
            {me?.name ? `, ${me.name}` : ""}. Here's where you stand.
          </p>
          <div className="mt-3 text-[13px] font-medium tracking-wide text-faint uppercase">Net worth</div>
          <div className="font-display num mt-1 text-6xl leading-none tracking-tight sm:text-7xl">{money(d.net_worth)}</div>
          {nw.length > 1 && (
            <p className="mt-3 flex items-center gap-2 text-sm">
              <span className={cx("num inline-flex items-center gap-1 font-medium", nwChange >= 0 ? "text-pos" : "text-neg")}>
                {nwChange >= 0 ? <TrendingUp className="size-4" /> : <TrendingDown className="size-4" />}
                {money(nwChange, null, { sign: true })}
              </span>
              <span className="text-muted">since last month</span>
            </p>
          )}
          <CurrencyNote className="mt-2" />
        </div>
        <div className="-mx-1 h-[150px]">
          {nw.length > 1 && (
            <BalanceArea id="nw" height={150} showAxis={false} data={nw.map((p) => ({ date: p.date, value: toNum(p.net_worth) }))} />
          )}
        </div>
      </section>

      <RuleSuggestions />

      {d.month.uncategorised > 0 && (
        <Link
          to="/transactions?q=is:uncategorized"
          className="animate-in flex items-center gap-3 rounded-2xl border border-accent/30 bg-accent-soft px-4 py-3 text-sm transition hover:brightness-110"
        >
          <Inbox className="size-5 text-accent" />
          <span>
            <strong className="font-semibold">{d.month.uncategorised}</strong> transaction{d.month.uncategorised === 1 ? "" : "s"} this month
            need{d.month.uncategorised === 1 ? "s" : ""} a category.
          </span>
          <ArrowRight className="ml-auto size-4 text-accent" />
        </Link>
      )}

      {/* Month at a glance */}
      <section className="grid gap-4 sm:grid-cols-3">
        <Card className="p-5">
          <div className="flex items-center justify-between text-[13px] text-muted">
            Spent this month
            {toNum(d.month.prev_expense) > 0 && (
              <span className="num text-xs text-faint">{Math.round((spent / toNum(d.month.prev_expense)) * 100)}% of last month's pace</span>
            )}
          </div>
          <Money value={spent} className="font-display mt-2 block text-4xl" />
          <p className="mt-1 text-xs text-faint">By this day last month: {money(d.month.prev_expense)} · all of it: {money(d.month.prev_expense_full)}</p>
        </Card>
        <Card className="p-5">
          <div className="flex items-center justify-between text-[13px] text-muted">
            Income this month {toNum(d.month.income) > 0 && <Delta now={toNum(d.month.income)} before={toNum(d.month.prev_income)} />}
          </div>
          <Money value={d.month.income} className="font-display mt-2 block text-4xl" />
          <p className="mt-1 text-xs text-faint">Last month: {money(d.month.prev_income_full)}</p>
        </Card>
        <Card className="p-5">
          <div className="flex items-center justify-between text-[13px] text-muted">
            Lowest point, next 30 days
            {lowest < 0 ? <Badge tone="neg">heads up</Badge> : <Badge tone="accent">on track</Badge>}
          </div>
          <Money value={lowest} className={cx("font-display mt-2 block text-4xl", lowest < 0 && "text-neg")} />
          <p className="mt-1 text-xs text-faint">
            around {date(d.forecast.lowest.date)} · ends near {money(d.forecast.end.balance, null, { compact: true })}
          </p>
        </Card>
      </section>

      <section className="grid gap-4 lg:grid-cols-[1.6fr_1fr]">
        <Card>
          <CardHeader title="Cash flow" subtitle="Income and spending, last 12 months" action={<Link to="/reports" className="text-xs text-accent hover:underline">Reports</Link>} />
          <div className="px-3 pb-4">{flow.data ? <CashFlowBars data={flow.data} /> : <Skeleton className="mx-2 h-[240px]" />}</div>
        </Card>
        <Card>
          <CardHeader title="Where it went" subtitle="This month by category" />
          {d.top_categories.length ? (
            <div className="flex flex-col items-center gap-5 px-5 pb-5 sm:flex-row lg:flex-col xl:flex-row">
              <CategoryDonut
                data={d.top_categories}
                size={168}
                center={
                  <>
                    <span className="text-[11px] text-faint uppercase">spent</span>
                    <Money value={totalCat} compact className="font-display text-2xl" />
                  </>
                }
              />
              <ul className="w-full flex-1 space-y-2">
                {d.top_categories.map((c) => (
                  <li key={c.name} className="flex items-center gap-2.5 text-sm">
                    <CategoryDot size="sm" icon={c.icon} color={c.color} />
                    <span className="flex-1 truncate">{c.name}</span>
                    <Money value={c.total} className="text-muted" />
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <p className="px-5 pb-6 text-sm text-muted">Nothing spent yet this month.</p>
          )}
        </Card>
      </section>

      <section className="grid gap-4 lg:grid-cols-3">
        <Card>
          <CardHeader title="Budgets" action={<Link to="/budgets" className="text-xs text-accent hover:underline">All</Link>} />
          <div className="space-y-4 px-5 pb-5">
            {!d.budgets.length && (
              <p className="text-sm text-muted">
                No budgets yet. <Link className="text-accent hover:underline" to="/budgets">Create one</Link>
              </p>
            )}
            {d.budgets.map((b) => (
              <div key={b.id}>
                <div className="mb-1.5 flex items-baseline justify-between gap-2 text-sm">
                  <span className="font-medium">{b.name}</span>
                  <span className="num text-xs text-muted">
                    <span className={cx(toNum(b.remaining) < 0 && "text-neg")}>{money(b.remaining, b.currency)}</span> left
                  </span>
                </div>
                <Progress value={b.percent} color={b.color} />
                {b.per_day_left && toNum(b.remaining) > 0 && (
                  <p className="mt-1 text-[11px] text-faint">{money(b.per_day_left, b.currency)} a day until {date(b.period_end)}</p>
                )}
              </div>
            ))}
          </div>
        </Card>

        <Card>
          <CardHeader title="Coming up" subtitle="Next 14 days" action={<Link to="/subscriptions" className="text-xs text-accent hover:underline">Subscriptions</Link>} />
          <ul className="px-2 pb-3">
            {!d.upcoming.length && <li className="px-3 pb-3 text-sm text-muted">Nothing scheduled.</li>}
            {d.upcoming.slice(0, 6).map((u) => (
              <li key={`${u.subscription_id}-${u.date}`} className="flex items-center gap-3 rounded-xl px-3 py-2">
                <span className="inline-flex size-9 flex-col items-center justify-center rounded-xl bg-surface-2 leading-none">
                  <span className="text-[9px] text-faint uppercase">{new Date(`${u.date}T12:00`).toLocaleDateString(uiLocale, { month: "short" })}</span>
                  <span className="num text-sm font-semibold">{u.date.slice(8)}</span>
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{u.name}</span>
                  <span className="block text-xs text-muted">
                    {relDays(u.date)}
                    {u.status === "detected" && " · unconfirmed"}
                  </span>
                </span>
                <Money value={-toNum(u.amount)} currency={u.currency} className="text-sm" />
              </li>
            ))}
          </ul>
        </Card>

        <Card>
          <CardHeader title="Accounts" action={<Link to="/accounts" className="text-xs text-accent hover:underline">Manage</Link>} />
          <ul className="px-2 pb-3">
            {d.accounts.map((a) => (
              <li key={a.id}>
                <Link to={`/accounts/${a.id}`} className="flex items-center gap-3 rounded-xl px-3 py-2 transition hover:bg-surface-2">
                  <span className="size-2.5 rounded-full" style={{ background: a.color ?? "var(--faint)" }} />
                  <span className="flex-1 truncate text-sm">{a.name}</span>
                  <Money value={a.balance} currency={a.currency} className={cx("text-sm font-medium", toNum(a.balance) < 0 && "text-neg")} />
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      </section>

      <Card>
        <CardHeader title="Latest" action={<Link to="/transactions" className="text-xs text-accent hover:underline">All transactions</Link>} />
        <div className="divide-y divide-line/60 pb-2">
          {d.recent.map((s, i) => (
            <TxRow key={s.id} s={s} previous={d.recent[i - 1]} onClick={() => setOpen(s.id)} />
          ))}
        </div>
      </Card>

      <TxSheet id={open} onClose={() => setOpen(null)} />
    </div>
  );
}

function DashboardSkeleton() {
  return (
    <div className="space-y-6">
      <Skeleton className="h-6 w-64" />
      <Skeleton className="h-20 w-80" />
      <div className="grid gap-4 sm:grid-cols-3">
        <Skeleton className="h-32" />
        <Skeleton className="h-32" />
        <Skeleton className="h-32" />
      </div>
      <Skeleton className="h-72" />
    </div>
  );
}

function Welcome() {
  return (
    <div className="animate-in mx-auto max-w-2xl pt-6">
      <h1 className="font-display text-5xl leading-tight">Let's get your money in one place.</h1>
      <p className="mt-3 text-muted">Bring in your history once, and Tallied keeps it categorised, budgeted and forecast from then on.</p>
      <div className="mt-8 grid gap-4 sm:grid-cols-2">
        <Link to="/import" className="group rounded-3xl border border-line bg-surface p-6 shadow-card transition hover:border-accent">
          <Upload className="size-6 text-accent" />
          <h2 className="mt-4 font-semibold">Import a statement</h2>
          <p className="mt-1 text-sm text-muted">CSV, Excel, camt.053 or MT940 from any bank. We figure out the columns.</p>
          <span className="mt-4 inline-flex items-center gap-1 text-sm text-accent">Start <ArrowRight className="size-4 transition group-hover:translate-x-0.5" /></span>
        </Link>
        <Link to="/settings/banks?add" className="group rounded-3xl border border-line bg-surface p-6 shadow-card transition hover:border-accent">
          <Sparkles className="size-6 text-accent" />
          <h2 className="mt-4 font-semibold">Connect your bank</h2>
          <p className="mt-1 text-sm text-muted">Pick your bank and log in once: read-only, synced a few times a day.</p>
          <span className="mt-4 inline-flex items-center gap-1 text-sm text-accent">Connect <ArrowRight className="size-4 transition group-hover:translate-x-0.5" /></span>
        </Link>
      </div>
      <Empty icon={CalendarClock} title="Or start fresh">
        Add an account by hand on the <Link to="/accounts" className="text-accent hover:underline">Accounts</Link> page.
      </Empty>
    </div>
  );
}
