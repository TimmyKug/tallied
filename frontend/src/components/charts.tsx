// Chart building blocks on Recharts, themed with the design tokens.

import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { cx, date, money, monthLabel, toNum } from "@/lib/format";
import type { CashFlowPoint, CategorySlice } from "@/lib/types";

type TipItem = { name?: string; value?: number | string; color?: string; dataKey?: string | number; payload?: Record<string, unknown> };

export function ChartTooltip({
  active,
  payload,
  label,
  labelFormat,
  currency,
}: {
  active?: boolean;
  payload?: TipItem[];
  label?: string | number;
  labelFormat?: (l: string) => string;
  currency?: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-xl border border-line bg-surface px-3 py-2 text-xs shadow-xl">
      {label !== undefined && <div className="mb-1 font-medium text-muted">{labelFormat ? labelFormat(String(label)) : label}</div>}
      {payload.map((p) => (
        <div key={String(p.dataKey ?? p.name)} className="flex items-center gap-2">
          <span className="size-2 rounded-full" style={{ background: p.color }} />
          <span className="text-muted">{p.name}</span>
          <span className="num ml-auto pl-3 font-medium">{money(Number(p.value), currency)}</span>
        </div>
      ))}
    </div>
  );
}

const axis = { stroke: "var(--faint)", fontSize: 11, tickLine: false, axisLine: false } as const;

/** Area chart for a balance over time, with an optional uncertainty band. */
export function BalanceArea({
  data,
  height = 220,
  band,
  color = "var(--accent)",
  showAxis = true,
  id = "bal",
  currency,
}: {
  data: { date: string; value: number; low?: number; high?: number }[];
  height?: number;
  band?: boolean;
  color?: string;
  showAxis?: boolean;
  id?: string;
  currency?: string;
}) {
  const values = data.flatMap((d) => [d.value, d.low ?? d.value, d.high ?? d.value]);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const pad = (max - min) * 0.12 || Math.abs(max) * 0.05 || 1;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={data.map((d) => ({ ...d, range: band ? [d.low, d.high] : undefined }))} margin={{ top: 8, right: 4, bottom: 0, left: 4 }}>
        <defs>
          <linearGradient id={`g-${id}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.32} />
            <stop offset="100%" stopColor={color} stopOpacity={0} />
          </linearGradient>
        </defs>
        {showAxis && <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 6" />}
        <XAxis dataKey="date" hide={!showAxis} {...axis} tickFormatter={(d) => date(d)} minTickGap={40} />
        <YAxis hide={!showAxis} domain={[min - pad, max + pad]} {...axis} width={56} tickFormatter={(v) => money(v, currency, { compact: true })} />
        <Tooltip
          cursor={{ stroke: "var(--faint)", strokeDasharray: "3 3" }}
          content={({ active, payload, label }) => (
            <ChartTooltip currency={currency} active={active} label={label} labelFormat={(l) => date(l, "long")} payload={(payload as unknown as TipItem[] | undefined)?.filter((p) => p.dataKey === "value").map((p) => ({ ...p, name: "Balance" }))} />
          )}
        />
        {band && <Area type="monotone" dataKey="range" stroke="none" fill={color} fillOpacity={0.1} isAnimationActive={false} />}
        <Area type="monotone" dataKey="value" stroke={color} strokeWidth={2.25} fill={`url(#g-${id})`} dot={false} activeDot={{ r: 4, strokeWidth: 0 }} />
      </AreaChart>
    </ResponsiveContainer>
  );
}

export function CashFlowBars({ data, height = 240 }: { data: CashFlowPoint[]; height?: number }) {
  const rows = data.map((d) => ({ period: d.period, Income: toNum(d.income), Spending: toNum(d.expense) }));
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={rows} barGap={3} margin={{ top: 8, right: 4, bottom: 0, left: 4 }}>
        <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 6" />
        <XAxis dataKey="period" {...axis} tickFormatter={(p) => monthLabel(p)} />
        <YAxis {...axis} width={52} tickFormatter={(v) => money(v, null, { compact: true })} />
        <Tooltip cursor={{ fill: "var(--surface-2)" }} content={<ChartTooltip labelFormat={(l) => monthLabel(l, true)} />} />
        <Bar dataKey="Income" fill="var(--accent)" radius={[6, 6, 2, 2]} maxBarSize={18} />
        <Bar dataKey="Spending" fill="var(--faint)" radius={[6, 6, 2, 2]} maxBarSize={18} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function CategoryDonut({
  data,
  size = 180,
  center,
}: {
  data: CategorySlice[];
  size?: number;
  center?: React.ReactNode;
}) {
  const rows = data.map((d) => ({ name: d.name, value: toNum(d.total), color: d.color ?? "#8d94a2" }));
  return (
    <div className="relative" style={{ width: size, height: size }}>
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie data={rows} dataKey="value" nameKey="name" innerRadius="72%" outerRadius="100%" paddingAngle={2} cornerRadius={4} stroke="none" startAngle={90} endAngle={-270}>
            {rows.map((r) => (
              <Cell key={r.name} fill={r.color} />
            ))}
          </Pie>
          <Tooltip content={<ChartTooltip />} />
        </PieChart>
      </ResponsiveContainer>
      {center && <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">{center}</div>}
    </div>
  );
}

export function Delta({ now, before, invert, className }: { now: number; before: number; invert?: boolean; className?: string }) {
  if (!before) return null;
  const pct = ((now - before) / Math.abs(before)) * 100;
  const good = invert ? pct <= 0 : pct >= 0;
  return (
    <span className={cx("num text-xs font-medium", good ? "text-pos" : "text-neg", className)}>
      {pct >= 0 ? "▲" : "▼"} {Math.abs(pct).toFixed(0)}%
    </span>
  );
}
