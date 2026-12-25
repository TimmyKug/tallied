import { useMutation } from "@tanstack/react-query";
import { PiggyBank, Plus, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { CurrencyNote } from "@/components/CurrencyNote";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CategoryDot, Dialog, Empty, ErrorNote, Field, Input, Money, PageHeader, Progress, Select, Skeleton } from "@/components/ui";
import { del, post, put } from "@/lib/api";
import { useTotal } from "@/lib/currencies";
import { cx, date, money, parseAmount, toNum } from "@/lib/format";
import { categoryIndex, useBudgets, useCategories, useLedgerRefresh } from "@/lib/queries";
import type { Budget, BudgetStatus } from "@/lib/types";
import { COLORS } from "./Accounts";
import { Goals } from "./Goals";

export default function Budgets() {
  const { data, isPending } = useBudgets();
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const [editing, setEditing] = useState<Budget | "new" | null>(null);
  const available = useTotal((data ?? []).map((b) => [b.available, b.budget.currency]));
  const spent = useTotal((data ?? []).map((b) => [b.spent, b.budget.currency]));

  return (
    <div>
      <PageHeader
        title="Budgets"
        subtitle={data?.length ? <><Money value={spent.sum} className="text-ink" /> of <Money value={available.sum} className="text-ink" /> spent this period</> : "Give every euro a job."}
        actions={<Button variant="primary" icon={Plus} onClick={() => setEditing("new")}>New budget</Button>}
      />
      <CurrencyNote missing={available.missing} className="-mt-3 mb-5" />
      {isPending ? (
        <div className="grid gap-4 md:grid-cols-2">{[1, 2].map((i) => <Skeleton key={i} className="h-44" />)}</div>
      ) : !data?.length ? (
        <Card>
          <Empty icon={PiggyBank} title="No budgets yet" action={<Button variant="primary" onClick={() => setEditing("new")}>Create a budget</Button>}>
            Set a monthly limit for one or more categories. Tallied warns you at 80% and when you go over.
          </Empty>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {data.map((b) => <BudgetCard key={b.budget.id} b={b} names={b.budget.category_ids.map((id) => idx.byId.get(id)).filter(Boolean).map((c) => c!)} onEdit={() => setEditing(b.budget)} />)}
        </div>
      )}
      <Goals />
      <BudgetDialog budget={editing} onClose={() => setEditing(null)} />
    </div>
  );
}

function BudgetCard({ b, names, onEdit }: { b: BudgetStatus; names: { id: number; name: string; icon: string | null; color: string | null }[]; onEdit: () => void }) {
  const remaining = toNum(b.remaining);
  const over = remaining < 0;
  const elapsed = (() => {
    const s = new Date(`${b.period_start}T00:00`).getTime();
    const e = new Date(`${b.period_end}T23:59`).getTime();
    return Math.min(100, Math.max(0, ((Date.now() - s) / (e - s)) * 100));
  })();
  const ahead = b.percent > elapsed + 10;
  return (
    <Card className="cursor-pointer p-5 transition hover:border-accent/50" as="article">
      <div onClick={onEdit}>
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="font-semibold">{b.budget.name}</h3>
            <p className="text-xs text-muted">
              {date(b.period_start)} – {date(b.period_end)}
              {b.budget.auto_budget === "rollover" && " · rolls over"}
            </p>
          </div>
          {over ? <Badge tone="neg">over by {money(-remaining, b.budget.currency)}</Badge> : ahead ? <Badge tone="warn">spending fast</Badge> : <Badge tone="accent">on track</Badge>}
        </div>
        <div className="mt-5 flex items-baseline justify-between">
          <Money value={b.spent} currency={b.budget.currency} className="font-display text-4xl" />
          <span className="text-sm text-muted">of <Money value={b.available} currency={b.budget.currency} /></span>
        </div>
        <div className="relative mt-3">
          <Progress value={b.percent} color={b.budget.color} className="h-2.5" />
          <div className="absolute -top-1 h-4.5 w-0.5 rounded bg-ink/40" style={{ left: `${elapsed}%` }} title="Today" />
        </div>
        <p className={cx("mt-2 text-xs", over ? "text-neg" : "text-muted")}>
          {over ? "Over budget." : <>{money(remaining, b.budget.currency)} left{b.per_day_left && <> · {money(b.per_day_left, b.budget.currency)} a day</>}</>}
        </p>
        <div className="mt-4 flex flex-wrap gap-1.5">
          {names.map((c) => (
            <Link key={c.id} to={`/transactions?q=category:"${c.name}"`} onClick={(e) => e.stopPropagation()} className="inline-flex items-center gap-1.5 rounded-full bg-surface-2 py-0.5 pr-2.5 pl-0.5 text-xs text-muted hover:text-ink">
              <CategoryDot size="sm" icon={c.icon} color={c.color} /> {c.name}
            </Link>
          ))}
        </div>
      </div>
    </Card>
  );
}

function BudgetDialog({ budget, onClose }: { budget: Budget | "new" | null; onClose: () => void }) {
  const isNew = budget === "new";
  const b = budget && budget !== "new" ? budget : null;
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const expenseCats = idx.sorted.filter((c) => c.kind !== "income");
  const [f, setF] = useState<{ name: string; amount: string; period: string; auto_budget: string; category_ids: number[]; color: string }>(
    { name: "", amount: "", period: "month", auto_budget: "reset", category_ids: [], color: COLORS[0] },
  );
  const [key, setKey] = useState<unknown>(null);
  if (budget !== key) {
    setKey(budget);
    if (b) setF({ name: b.name, amount: String(toNum(b.amount)), period: b.period, auto_budget: b.auto_budget, category_ids: b.category_ids, color: b.color ?? COLORS[0] });
    else if (isNew) setF({ name: "", amount: "", period: "month", auto_budget: "reset", category_ids: [], color: COLORS[0] });
  }
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () => {
      const body = { ...f, amount: parseAmount(f.amount) };
      return b ? put(`/budgets/${b.id}`, body) : post("/budgets", body);
    },
    onSuccess: () => (refresh(), toast.ok("Budget saved"), onClose()),
  });
  const remove = useMutation({ mutationFn: () => del(`/budgets/${b!.id}`), onSuccess: () => (refresh(), toast.ok("Budget deleted"), onClose()) });
  const set = (k: "name" | "amount" | "period" | "auto_budget") => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  return (
    <Dialog open={!!budget} onClose={onClose} title={b ? "Edit budget" : "New budget"}>
      <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), save.mutate())}>
        <Field label="Name"><Input required autoFocus value={f.name} onChange={set("name")} placeholder="Groceries" /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Amount"><Input required inputMode="decimal" value={f.amount} onChange={set("amount")} placeholder="400" /></Field>
          <Field label="Every">
            <Select value={f.period} onChange={set("period")}>
              <option value="week">week</option>
              <option value="month">month</option>
              <option value="quarter">quarter</option>
              <option value="year">year</option>
            </Select>
          </Field>
        </div>
        <Field label="Leftover money" hint="Rollover carries unspent (or overspent) amounts into the next period.">
          <Select value={f.auto_budget} onChange={set("auto_budget")}>
            <option value="reset">Starts fresh each period</option>
            <option value="rollover">Rolls over</option>
          </Select>
        </Field>
        <div>
          <span className="mb-1.5 block text-[13px] font-medium text-muted">Categories</span>
          <div className="flex max-h-48 flex-wrap gap-1.5 overflow-y-auto rounded-xl border border-line p-2">
            {expenseCats.map((c) => {
              const on = f.category_ids.includes(c.id);
              return (
                <button
                  type="button"
                  key={c.id}
                  onClick={() => setF((x) => ({ ...x, category_ids: on ? x.category_ids.filter((i) => i !== c.id) : [...x.category_ids, c.id] }))}
                  className={cx("rounded-full border px-2.5 py-1 text-xs transition", on ? "border-accent bg-accent-soft text-accent" : "border-line text-muted hover:text-ink")}
                >
                  {idx.fullName(c)}
                </button>
              );
            })}
          </div>
        </div>
        <div className="flex gap-2">
          {COLORS.map((c) => (
            <button type="button" key={c} aria-label={c} onClick={() => setF((x) => ({ ...x, color: c }))} className={cx("size-7 rounded-full", f.color === c && "ring-2 ring-ink ring-offset-2 ring-offset-surface")} style={{ background: c }} />
          ))}
        </div>
        <ErrorNote error={save.error} />
        <div className="flex gap-2">
          {b && <Button type="button" variant="danger" icon={Trash2} onClick={() => confirm("Delete this budget?") && remove.mutate()}>Delete</Button>}
          <Button variant="primary" className="flex-1" type="submit" loading={save.isPending}>Save</Button>
        </div>
      </form>
    </Dialog>
  );
}
