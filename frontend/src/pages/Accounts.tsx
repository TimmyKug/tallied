import { useMutation } from "@tanstack/react-query";
import { CreditCard, Landmark, PiggyBank, Plus, Wallet } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { CurrencySelect } from "@/components/CurrencySelect";
import { CurrencyNote } from "@/components/CurrencyNote";
import { DuplicatesBanner } from "@/components/DuplicatesBanner";
import { useToast } from "@/components/toast";
import { Button, Card, Dialog, Empty, ErrorNote, Field, Input, Money, PageHeader, Select, Skeleton } from "@/components/ui";
import { post } from "@/lib/api";
import { useTotal } from "@/lib/currencies";
import { cx, date, isOwn, mainCurrency, parseAmount, toNum } from "@/lib/format";
import { useAccounts, useLedgerRefresh } from "@/lib/queries";
import type { Account } from "@/lib/types";

export const ROLE_LABELS: Record<string, string> = {
  checking: "Checking account",
  savings: "Savings account",
  depot: "Investment depot",
  credit_card: "Credit card",
  loan: "Loan",
  cash_wallet: "Cash",
  other: "Other",
};

function subtitle(a: Account) {
  const iban = maskIban(a.iban);
  if (iban) return <span className="font-mono">{iban}</span>;
  if (a.valued_at) return `Market value · ${date(a.valued_at)}`;
  return ROLE_LABELS[a.role ?? ""] ?? a.type;
}

const GROUPS: { title: string; icon: typeof Wallet; match: (a: Account) => boolean }[] = [
  { title: "Everyday", icon: Landmark, match: (a) => a.type === "asset" && (!a.role || a.role === "checking" || a.role === "other") },
  { title: "Savings & investments", icon: PiggyBank, match: (a) => a.type === "asset" && (a.role === "savings" || a.role === "depot") },
  { title: "Cards & loans", icon: CreditCard, match: (a) => a.type === "liability" },
  { title: "Cash", icon: Wallet, match: (a) => a.type === "cash" },
];

export const COLORS = ["#5eead4", "#a78bfa", "#fbbf24", "#f472b6", "#60a5fa", "#4ade80", "#fb923c", "#94a3b8"];

export function maskIban(iban: string | null) {
  if (!iban) return null;
  return `${iban.slice(0, 4)} ···· ${iban.slice(-4)}`;
}

export default function Accounts() {
  const { data, isPending } = useAccounts();
  const [adding, setAdding] = useState(false);
  const own = (data ?? []).filter((a) => isOwn(a.type));
  const total = useTotal(own.filter((a) => a.include_in_net_worth).map((a) => [a.balance, a.currency]));

  return (
    <div>
      <PageHeader
        title="Accounts"
        subtitle={own.length ? <>Together <Money value={total.sum} className="font-medium text-ink" /></> : undefined}
        actions={<Button variant="primary" icon={Plus} onClick={() => setAdding(true)}>Add account</Button>}
      />
      <CurrencyNote missing={total.missing} className="-mt-3 mb-5" />
      <DuplicatesBanner />
      {isPending ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">{[1, 2, 3].map((i) => <Skeleton key={i} className="h-36" />)}</div>
      ) : !own.length ? (
        <Card>
          <Empty icon={Landmark} title="No accounts yet" action={<Button variant="primary" onClick={() => setAdding(true)}>Add your first account</Button>}>
            Accounts are also created automatically when you import a statement or connect a bank.
          </Empty>
        </Card>
      ) : (
        <div className="space-y-8">
          {GROUPS.map((g) => {
            const list = own.filter(g.match);
            if (!list.length) return null;
            return (
              <section key={g.title}>
                <h2 className="mb-3 flex items-center gap-2 text-sm font-medium text-muted">
                  <g.icon className="size-4" /> {g.title}
                </h2>
                <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
                  {list.map((a) => (
                    <Link key={a.id} to={`/accounts/${a.id}`} className="group">
                      <Card className="relative h-full overflow-hidden p-5 transition group-hover:-translate-y-0.5 group-hover:border-accent/50">
                        <div className="absolute inset-x-0 top-0 h-1" style={{ background: a.color ?? "var(--faint)" }} />
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="truncate font-semibold">{a.name}</div>
                            <div className="mt-0.5 text-xs text-faint">{subtitle(a)}</div>
                          </div>
                          {!a.active && <span className="text-xs text-faint">closed</span>}
                        </div>
                        <Money value={a.balance} currency={a.currency} className={cx("font-display mt-6 block text-4xl", toNum(a.balance) < 0 && "text-neg")} />
                      </Card>
                    </Link>
                  ))}
                </div>
              </section>
            );
          })}
        </div>
      )}
      <AccountDialog open={adding} onClose={() => setAdding(false)} />
    </div>
  );
}

export function AccountDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [f, setF] = useState({ name: "", kind: "checking", iban: "", currency: mainCurrency(), opening_balance: "0", opening_date: "", color: COLORS[0] });
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const create = useMutation({
    mutationFn: () => {
      const type = f.kind === "credit_card" || f.kind === "loan" ? "liability" : f.kind === "cash_wallet" ? "cash" : "asset";
      return post("/accounts", {
        name: f.name,
        type,
        role: f.kind,
        iban: f.iban || null,
        currency: f.currency,
        opening_balance: parseAmount(f.opening_balance) || "0",
        opening_date: f.opening_date || null,
        color: f.color,
      });
    },
    onSuccess: () => {
      refresh();
      toast.ok("Account added");
      onClose();
    },
  });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  return (
    <Dialog open={open} onClose={onClose} title="New account">
      <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), create.mutate())}>
        <Field label="Name">
          <Input required autoFocus value={f.name} onChange={set("name")} placeholder="Everyday account" />
        </Field>
        <Field label="Kind">
          <Select value={f.kind} onChange={set("kind")}>
            {Object.entries(ROLE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </Select>
        </Field>
        <Field label="IBAN" hint="Lets imports and transfers find this account.">
          <Input value={f.iban} onChange={set("iban")} placeholder="Optional" className="font-mono" />
        </Field>
        <div className="grid grid-cols-[1fr_1.4fr_1.4fr] gap-3">
          <Field label="Currency">
            <CurrencySelect value={f.currency} onChange={(currency) => setF((x) => ({ ...x, currency }))} />
          </Field>
          <Field label="Opening balance">
            <Input inputMode="decimal" value={f.opening_balance} onChange={set("opening_balance")} />
          </Field>
          <Field label="As of">
            <Input type="date" value={f.opening_date} onChange={set("opening_date")} />
          </Field>
        </div>
        <div>
          <span className="mb-1.5 block text-[13px] font-medium text-muted">Colour</span>
          <div className="flex gap-2">
            {COLORS.map((c) => (
              <button
                type="button"
                key={c}
                aria-label={c}
                onClick={() => setF((x) => ({ ...x, color: c }))}
                className={cx("size-7 rounded-full transition", f.color === c && "ring-2 ring-ink ring-offset-2 ring-offset-surface")}
                style={{ background: c }}
              />
            ))}
          </div>
        </div>
        <ErrorNote error={create.error} />
        <Button variant="primary" className="w-full" type="submit" loading={create.isPending}>
          Add account
        </Button>
      </form>
    </Dialog>
  );
}
