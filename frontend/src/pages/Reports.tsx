import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { Layer, Rectangle, ResponsiveContainer, Sankey, Tooltip } from "recharts";
import { BalanceArea, CashFlowBars, ChartTooltip } from "@/components/charts";
import { CurrencyNote } from "@/components/CurrencyNote";
import { Card, CardHeader, CategoryDot, Money, PageHeader, Skeleton } from "@/components/ui";
import { get } from "@/lib/api";
import { cx, money, toNum } from "@/lib/format";
import type { CashFlowPoint, CategorySlice, ForecastPoint } from "@/lib/types";

const iso = (d: Date) => d.toLocaleDateString("sv-SE");
function presets() {
  const t = new Date();
  const y = t.getFullYear();
  const m = t.getMonth();
  return [
    { label: "This month", start: iso(new Date(y, m, 1)), end: iso(t) },
    { label: "Last month", start: iso(new Date(y, m - 1, 1)), end: iso(new Date(y, m, 0)) },
    { label: "3 months", start: iso(new Date(y, m - 2, 1)), end: iso(t) },
    { label: "This year", start: iso(new Date(y, 0, 1)), end: iso(t) },
    { label: "12 months", start: iso(new Date(y, m - 11, 1)), end: iso(t) },
  ];
}

type SankeyData = { nodes: { name: string; color: string; kind: string }[]; links: { source: number; target: number; value: string }[] };

export default function Reports() {
  const ranges = presets();
  const [r, setR] = useState(ranges[4]);
  const params = { start: r.start, end: r.end };
  const flow = useQuery({ queryKey: ["insights", "cash-flow", r], queryFn: () => get<CashFlowPoint[]>("/insights/cash-flow", params) });
  const cats = useQuery({ queryKey: ["insights", "categories", r], queryFn: () => get<CategorySlice[]>("/insights/categories", params) });
  const sankey = useQuery({ queryKey: ["insights", "sankey", r], queryFn: () => get<SankeyData>("/insights/sankey", params) });
  const payees = useQuery({ queryKey: ["insights", "payees", r], queryFn: () => get<{ account_id: number; name: string; total: string; count: number }[]>("/insights/payees", { ...params, limit: 10 }) });
  const forecast = useQuery({ queryKey: ["insights", "forecast", 90], queryFn: () => get<{ points: ForecastPoint[]; lowest: { date: string; balance: string }; daily_variable: string; monthly_income: string }>("/insights/forecast", { days: 90 }) });
  const netWorth = useQuery({ queryKey: ["insights", "net-worth", 24], queryFn: () => get<{ date: string; net_worth: string }[]>("/insights/net-worth", { months: 24 }) });

  const income = (flow.data ?? []).reduce((a, p) => a + toNum(p.income), 0);
  const expense = (flow.data ?? []).reduce((a, p) => a + toNum(p.expense), 0);
  const rate = income ? ((income - expense) / income) * 100 : 0;
  const maxCat = Math.max(...(cats.data ?? []).map((c) => toNum(c.total)), 1);

  return (
    <div className="space-y-6">
      <PageHeader title="Reports" subtitle="Patterns, not just numbers." />
      <div className="-mt-2 flex gap-2 overflow-x-auto pb-1">
        {ranges.map((p) => (
          <button key={p.label} onClick={() => setR(p)} className={cx("h-8 shrink-0 rounded-full border px-3 text-[13px] font-medium", r.label === p.label ? "border-accent bg-accent-soft text-accent" : "border-line bg-surface text-muted hover:text-ink")}>
            {p.label}
          </button>
        ))}
      </div>
      <CurrencyNote />

      <section className="grid gap-4 sm:grid-cols-3">
        <Card className="p-5"><div className="text-[13px] text-muted">Income</div><Money value={income} className="font-display mt-1 block text-4xl text-pos" /></Card>
        <Card className="p-5"><div className="text-[13px] text-muted">Spending</div><Money value={expense} className="font-display mt-1 block text-4xl" /></Card>
        <Card className="p-5">
          <div className="text-[13px] text-muted">Savings rate</div>
          <div className={cx("font-display num mt-1 text-4xl", rate < 0 && "text-neg")}>{rate.toFixed(0)}%</div>
          <div className="text-xs text-faint">{money(income - expense, null, { sign: true })} kept</div>
        </Card>
      </section>

      <Card>
        <CardHeader title="Money flow" subtitle="From income to where it went" />
        <div className="px-2 pb-4">{sankey.data && sankey.data.links.length ? <MoneyFlow data={sankey.data} /> : <Skeleton className="mx-3 h-[360px]" />}</div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2 lg:items-start">
        <Card>
          <CardHeader title="Cash flow" />
          <div className="px-3 pb-4">{flow.data ? <CashFlowBars data={flow.data} /> : <Skeleton className="mx-2 h-[240px]" />}</div>
        </Card>
        <Card>
          <CardHeader title="By category" />
          <ul className="space-y-3 px-5 pb-5">
            {cats.data?.map((c) => (
              <li key={c.name}>
                <Link to={c.category_id ? `/transactions?q=category:"${c.name}" after:${r.start} before:${r.end}` : `/transactions?q=is:uncategorized after:${r.start}`} className="group block">
                  <div className="mb-1 flex items-center gap-2.5 text-sm">
                    <CategoryDot size="sm" icon={c.icon} color={c.color} />
                    <span className="flex-1 truncate group-hover:text-accent">{c.name}</span>
                    <span className="text-xs text-faint">{(c.share * 100).toFixed(0)}%</span>
                    <Money value={c.total} className="w-24 text-right font-medium" />
                  </div>
                  <div className="ml-[38px] h-1.5 overflow-hidden rounded-full bg-surface-3">
                    <div className="h-full rounded-full" style={{ width: `${(toNum(c.total) / maxCat) * 100}%`, background: c.color ?? "var(--faint)" }} />
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="Forecast" subtitle={forecast.data ? `Next 90 days · ~${money(forecast.data.daily_variable)} a day of everyday spending` : undefined} />
          <div className="px-3 pb-4">
            {forecast.data ? <BalanceArea id="fc" band data={forecast.data.points.map((p) => ({ date: p.date, value: toNum(p.balance), low: toNum(p.low), high: toNum(p.high) }))} /> : <Skeleton className="mx-2 h-[220px]" />}
          </div>
        </Card>
        <Card>
          <CardHeader title="Net worth" subtitle="Last two years" />
          <div className="px-3 pb-4">
            {netWorth.data ? <BalanceArea id="nw2" color="#a78bfa" data={netWorth.data.map((p) => ({ date: p.date, value: toNum(p.net_worth) }))} /> : <Skeleton className="mx-2 h-[220px]" />}
          </div>
        </Card>
      </div>

      <Card>
        <CardHeader title="Top payees" />
        <ol className="divide-y divide-line/60 pb-2">
          {payees.data?.map((p, i) => (
            <li key={p.account_id}>
              <Link to={`/transactions?q=payee:"${p.name}" after:${r.start} before:${r.end}`} className="flex items-center gap-4 px-5 py-2.5 text-sm hover:bg-surface-2">
                <span className="num w-5 text-faint">{i + 1}</span>
                <span className="flex-1 truncate">{p.name}</span>
                <span className="text-xs text-faint">{p.count}×</span>
                <Money value={p.total} className="w-28 text-right font-medium" />
              </Link>
            </li>
          ))}
        </ol>
      </Card>
    </div>
  );
}

function MoneyFlow({ data }: { data: SankeyData }) {
  const nodes = data.nodes.map((n) => ({ ...n }));
  const links = data.links.map((l) => ({ ...l, value: toNum(l.value) })).filter((l) => l.value > 0);
  return (
    <ResponsiveContainer width="100%" height={380}>
      <Sankey
        data={{ nodes, links }}
        nodePadding={18}
        nodeWidth={10}
        margin={{ top: 10, right: 150, bottom: 10, left: 10 }}
        link={(props) => {
          const { sourceX, targetX, sourceY, targetY, sourceControlX, targetControlX, linkWidth } = props;
          const payload = props.payload as unknown as { target: { color?: string } };
          return (
            <path
              d={`M${sourceX},${sourceY} C${sourceControlX},${sourceY} ${targetControlX},${targetY} ${targetX},${targetY}`}
              fill="none"
              stroke={payload.target.color ?? "var(--faint)"}
              strokeOpacity={0.28}
              strokeWidth={Math.max(1, linkWidth)}
            />
          );
        }}
        node={(props: { x: number; y: number; width: number; height: number; index: number; payload: { name: string; color?: string; value: number } }) => {
          const { x, y, width, height, payload } = props;
          return (
            <Layer>
              <Rectangle x={x} y={y} width={width} height={height} fill={payload.color ?? "var(--accent)"} radius={3} />
              {height > 3 && (
                <text x={x + width + 8} y={y + height / 2} dominantBaseline="middle" fontSize={12} className="fill-ink">
                  {payload.name} <tspan className="fill-muted">{money(payload.value, null, { compact: true })}</tspan>
                </text>
              )}
            </Layer>
          );
        }}
      >
        <Tooltip content={<ChartTooltip />} />
      </Sankey>
    </ResponsiveContainer>
  );
}
