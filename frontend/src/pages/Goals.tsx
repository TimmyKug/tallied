import { useMutation, useQuery } from "@tanstack/react-query";
import { Plus, Target, Trash2 } from "lucide-react";
import { useState } from "react";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, Dialog, Empty, ErrorNote, Field, Input, Money } from "@/components/ui";
import { del, get, patch, post } from "@/lib/api";
import { cx, date, mainCurrency, money, parseAmount, relDays, toNum } from "@/lib/format";
import type { Goal } from "@/lib/types";
import { COLORS } from "./Accounts";

/** Savings goals ("piggy banks"): a target, what's put aside so far, and what it takes per month. */
export function Goals() {
  const { data, refetch } = useQuery({ queryKey: ["goals"], queryFn: () => get<Goal[]>("/piggy-banks") });
  const [editing, setEditing] = useState<Goal | "new" | null>(null);
  return (
    <Card className="mt-6">
      <CardHeader
        title="Savings goals"
        subtitle="Put money aside for something, and see what it takes each month."
        action={<Button size="sm" icon={Plus} onClick={() => setEditing("new")}>New goal</Button>}
      />
      {!data?.length ? (
        <Empty icon={Target} title="No goals yet" action={<Button onClick={() => setEditing("new")}>Set a goal</Button>}>
          A holiday, a new laptop, a cushion of three months' rent.
        </Empty>
      ) : (
        <div className="grid gap-3 px-5 pb-5 md:grid-cols-2">
          {data.map((g) => <GoalCard key={g.id} g={g} onEdit={() => setEditing(g)} onChanged={refetch} />)}
        </div>
      )}
      <GoalDialog goal={editing} onClose={() => setEditing(null)} onSaved={refetch} />
    </Card>
  );
}

function GoalCard({ g, onEdit, onChanged }: { g: Goal; onEdit: () => void; onChanged: () => void }) {
  const saved = toNum(g.saved_amount);
  const target = toNum(g.target_amount);
  const pct = target ? Math.min(100, (saved / target) * 100) : 0;
  const done = saved >= target;
  const toast = useToast();
  const [adding, setAdding] = useState("");
  const add = useMutation({
    mutationFn: (amount: number) => patch(`/piggy-banks/${g.id}`, { saved_amount: (saved + amount).toFixed(2) }),
    onSuccess: () => (setAdding(""), onChanged(), toast.ok("Saved")),
    onError: toast.error,
  });
  return (
    <article className="rounded-2xl border border-line bg-surface-2/50 p-4">
      <button onClick={onEdit} className="block w-full text-left">
        <div className="flex items-start justify-between gap-3">
          <h3 className="font-semibold">{g.name}</h3>
          {done ? (
            <Badge tone="pos">reached</Badge>
          ) : g.target_date ? (
            <Badge>{relDays(g.target_date)}</Badge>
          ) : null}
        </div>
        <div className="mt-3 flex items-baseline justify-between">
          <Money value={saved} currency={g.currency} className="font-display text-3xl" />
          <span className="text-sm text-muted">of <Money value={target} currency={g.currency} /></span>
        </div>
        <div className="mt-2 h-2.5 overflow-hidden rounded-full bg-surface-3">
          <div className="h-full rounded-full transition-[width] duration-700 ease-out" style={{ width: `${pct}%`, background: g.color ?? "var(--accent)" }} />
        </div>
        <p className="mt-2 text-xs text-muted">
          {done
            ? "Done. Well saved."
            : g.monthly_needed && g.target_date
              ? <>{money(g.monthly_needed, g.currency)} a month to reach it by {date(g.target_date)}</>
              : <>{money(target - saved, g.currency)} to go</>}
        </p>
      </button>
      {!done && (
        <form
          className="mt-3 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const n = Number(parseAmount(adding));
            if (n) add.mutate(n);
          }}
        >
          <Input inputMode="decimal" placeholder="Add an amount" value={adding} onChange={(e) => setAdding(e.target.value)} className="h-9 flex-1" />
          <Button size="sm" type="submit" loading={add.isPending} disabled={!adding}>Add</Button>
        </form>
      )}
    </article>
  );
}

function GoalDialog({ goal, onClose, onSaved }: { goal: Goal | "new" | null; onClose: () => void; onSaved: () => void }) {
  const g = goal && goal !== "new" ? goal : null;
  const empty = { name: "", target_amount: "", saved_amount: "", currency: mainCurrency(), target_date: "", color: COLORS[1] };
  const [f, setF] = useState(empty);
  const [key, setKey] = useState<unknown>(null);
  if (goal !== key) {
    setKey(goal);
    setF(
      g
        ? { name: g.name, target_amount: String(toNum(g.target_amount)), saved_amount: String(toNum(g.saved_amount)), currency: g.currency, target_date: g.target_date ?? "", color: g.color ?? COLORS[1] }
        : empty,
    );
  }
  const toast = useToast();
  const save = useMutation({
    mutationFn: () => {
      const body = {
        name: f.name,
        target_amount: parseAmount(f.target_amount),
        saved_amount: parseAmount(f.saved_amount || "0"),
        currency: f.currency,
        target_date: f.target_date || null,
        color: f.color,
      };
      return g ? patch(`/piggy-banks/${g.id}`, body) : post("/piggy-banks", body);
    },
    onSuccess: () => (onSaved(), toast.ok("Goal saved"), onClose()),
  });
  const remove = useMutation({ mutationFn: () => del(`/piggy-banks/${g!.id}`), onSuccess: () => (onSaved(), toast.ok("Goal deleted"), onClose()) });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  return (
    <Dialog open={!!goal} onClose={onClose} title={g ? "Edit goal" : "New savings goal"}>
      <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), save.mutate())}>
        <Field label="What for"><Input required autoFocus value={f.name} onChange={set("name")} placeholder="Summer holiday" /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Target"><Input required inputMode="decimal" value={f.target_amount} onChange={set("target_amount")} placeholder="1500" /></Field>
          <Field label="Saved so far"><Input inputMode="decimal" value={f.saved_amount} onChange={set("saved_amount")} placeholder="0" /></Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Currency">
            <Input required minLength={3} maxLength={3} value={f.currency} onChange={(e) => setF((x) => ({ ...x, currency: e.target.value.toUpperCase() }))} />
          </Field>
          <Field label="By when" hint="Optional. Tallied works out the monthly amount."><Input type="date" value={f.target_date} onChange={set("target_date")} /></Field>
        </div>
        <div className="flex gap-2">
          {COLORS.map((c) => (
            <button type="button" key={c} aria-label={c} onClick={() => setF((x) => ({ ...x, color: c }))} className={cx("size-7 rounded-full", f.color === c && "ring-2 ring-ink ring-offset-2 ring-offset-surface")} style={{ background: c }} />
          ))}
        </div>
        <ErrorNote error={save.error} />
        <div className="flex gap-2">
          {g && <Button type="button" variant="danger" icon={Trash2} onClick={() => confirm("Delete this goal?") && remove.mutate()}>Delete</Button>}
          <Button variant="primary" className="flex-1" type="submit" loading={save.isPending}>Save</Button>
        </div>
      </form>
    </Dialog>
  );
}
