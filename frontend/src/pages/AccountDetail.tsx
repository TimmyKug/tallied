import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowLeft, Archive, Eraser, Merge, Pencil } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { BalanceArea } from "@/components/charts";
import { Holdings } from "@/components/Holdings";
import { useToast } from "@/components/toast";
import { TxRow } from "@/components/TxRow";
import { TxSheet } from "@/components/TxSheet";
import { CurrencySelect } from "@/components/CurrencySelect";
import { Button, Card, CardHeader, Dialog, ErrorNote, Field, Input, Money, Select, Skeleton } from "@/components/ui";
import { get, patch, post } from "@/lib/api";
import { cx, date, isOwn, parseAmount, toNum } from "@/lib/format";
import { useAccounts, useLedgerRefresh } from "@/lib/queries";
import type { Account, TxPage } from "@/lib/types";
import { maskIban } from "./Accounts";

const RANGES = [
  { label: "3M", days: 90 },
  { label: "1Y", days: 365 },
  { label: "All", days: 3650 },
];

export default function AccountDetail() {
  const id = Number(useParams().id);
  const [range, setRange] = useState(365);
  const [open, setOpen] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const account = useQuery({ queryKey: ["accounts", id], queryFn: () => get<Account>(`/accounts/${id}`) });
  const start = new Date(Date.now() - range * 86400000).toLocaleDateString("sv-SE");
  const history = useQuery({
    queryKey: ["accounts", id, "history", range],
    queryFn: () => get<{ date: string; balance: string }[]>(`/accounts/${id}/history`, { start }),
  });
  const txs = useQuery({
    queryKey: ["transactions", "account", id],
    queryFn: () => get<TxPage>("/transactions", { account_id: id, limit: 40 }),
  });
  const a = account.data;

  return (
    <div className="space-y-6">
      <Link to="/accounts" className="inline-flex items-center gap-1 text-sm text-muted hover:text-ink">
        <ArrowLeft className="size-4" /> Accounts
      </Link>
      {!a ? (
        <Skeleton className="h-24 w-72" />
      ) : (
        <header className="animate-in flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-sm text-muted">
              <span className="size-2.5 rounded-full" style={{ background: a.color ?? "var(--faint)" }} />
              {a.name}
              {maskIban(a.iban) && <span className="font-mono text-xs text-faint">{maskIban(a.iban)}</span>}
            </div>
            <Money value={a.balance} currency={a.currency} className={cx("font-display mt-2 block text-6xl leading-none", toNum(a.balance) < 0 && "text-neg")} />
            {a.valued_at && <p className="mt-2 text-sm text-muted">Market value on {date(a.valued_at, "long")}</p>}
          </div>
          <Button icon={Pencil} onClick={() => setEditing(true)}>
            Edit
          </Button>
        </header>
      )}
      {a && (a.role === "depot" || a.valued_at) && <Holdings account={a} />}
      {!a?.valued_at && (
        <Card>
          <CardHeader
            title="Balance"
            action={
              <div className="flex gap-1 rounded-xl bg-surface-2 p-1">
                {RANGES.map((r) => (
                  <button
                    key={r.label}
                    onClick={() => setRange(r.days)}
                    className={cx("h-7 rounded-lg px-2.5 text-xs font-medium", range === r.days ? "bg-surface text-ink shadow" : "text-muted")}
                  >
                    {r.label}
                  </button>
                ))}
              </div>
            }
          />
          <div className="px-3 pb-4">
            {history.data ? (
              <BalanceArea id={`acct-${id}`} currency={a?.currency} color={a?.color ?? undefined} data={history.data.map((p) => ({ date: p.date, value: toNum(p.balance) }))} />
            ) : (
              <Skeleton className="mx-2 h-[220px]" />
          )}
        </div>
      </Card>
      )}
      <Card>
        <CardHeader title="Recent activity" action={<Link to={`/transactions?q=account:${id}`} className="text-xs text-accent hover:underline">All</Link>} />
        <div className="divide-y divide-line/60 pb-2">
          {txs.data?.items.map((s, i, all) => <TxRow key={s.id} s={s} previous={all[i - 1]} showAccount={false} account={id} onClick={() => setOpen(s.id)} />)}
          {txs.data && !txs.data.items.length && <p className="px-5 pb-4 text-sm text-muted">No transactions yet.</p>}
        </div>
      </Card>
      <TxSheet id={open} account={id} onClose={() => setOpen(null)} />
      {a && <EditAccount account={a} open={editing} onClose={() => setEditing(false)} />}
    </div>
  );
}

function EditAccount({ account, open, onClose }: { account: Account; open: boolean; onClose: () => void }) {
  const [f, setF] = useState({ name: account.name, iban: account.iban ?? "", currency: account.currency, opening_balance: account.opening_balance, opening_date: account.opening_date ?? "" });
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => patch(`/accounts/${account.id}`, body),
    onSuccess: () => (refresh(), toast.ok("Saved"), onClose()),
  });
  const reset = useMutation({
    mutationFn: () => post<{ deleted: number }>(`/accounts/${account.id}/reset`),
    onSuccess: (r) => (refresh(), toast.ok(`Account reset: ${r.deleted} transactions deleted`), onClose()),
  });
  const navigate = useNavigate();
  const { data: accounts } = useAccounts();
  const targets = (accounts ?? []).filter((x) => isOwn(x.type) && x.id !== account.id && x.currency === account.currency);
  const [target, setTarget] = useState("");
  const merge = useMutation({
    mutationFn: () => post<Account>(`/accounts/${account.id}/merge-into/${target}`),
    onSuccess: (a) => (refresh(), toast.ok(`Merged into ${a.name}`), onClose(), navigate(`/accounts/${a.id}`, { replace: true })),
  });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  return (
    <Dialog open={open} onClose={onClose} title="Edit account">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ name: f.name, iban: f.iban || null, currency: f.currency === account.currency ? undefined : f.currency, opening_balance: parseAmount(String(f.opening_balance)), opening_date: f.opening_date || null });
        }}
      >
        <Field label="Name"><Input required value={f.name} onChange={set("name")} /></Field>
        <Field label="IBAN"><Input value={f.iban} onChange={set("iban")} className="font-mono" /></Field>
        <Field label="Currency" hint={f.currency !== account.currency ? `Its amounts stay as they are and count as ${f.currency} from now on.` : undefined}>
          <CurrencySelect value={f.currency} onChange={(currency) => setF((x) => ({ ...x, currency }))} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Opening balance"><Input inputMode="decimal" value={f.opening_balance} onChange={set("opening_balance")} /></Field>
          <Field label="As of"><Input type="date" value={f.opening_date} onChange={set("opening_date")} /></Field>
        </div>
        <ErrorNote error={save.error ?? reset.error ?? merge.error} />
        <div className="flex gap-2">
          <Button type="button" variant="danger" icon={Archive} onClick={() => save.mutate({ active: !account.active })}>
            {account.active ? "Close account" : "Reopen"}
          </Button>
          <Button variant="primary" className="flex-1" type="submit" loading={save.isPending}>Save</Button>
        </div>
        {isOwn(account.type) && targets.length > 0 && (
          <div className="border-t border-line/60 pt-4">
            <Field label="Same bank account as" hint="For an account that is here twice, e.g. from Finanzguru and from the bank connection. Transactions both have are merged; categories, tags and notes stay.">
              <div className="flex gap-2">
                <Select value={target} onChange={(e) => setTarget(e.target.value)}>
                  <option value="">Choose…</option>
                  {targets.map((x) => (
                    <option key={x.id} value={x.id}>{x.name}</option>
                  ))}
                </Select>
                <Button
                  type="button"
                  icon={Merge}
                  disabled={!target}
                  loading={merge.isPending}
                  onClick={() =>
                    confirm(`Merge "${account.name}" into "${targets.find((x) => x.id === Number(target))?.name}"? All its transactions move there and "${account.name}" is removed. This can't be undone.`) && merge.mutate()
                  }
                >
                  Merge
                </Button>
              </div>
            </Field>
          </div>
        )}
        {isOwn(account.type) && (
          <div className="border-t border-line/60 pt-4">
            <Button
              type="button"
              variant="ghost"
              icon={Eraser}
              loading={reset.isPending}
              onClick={() =>
                confirm(`Reset "${account.name}"? This deletes every transaction of this account (a transfer stays in the other account if that has its own booking of it), forgets its imports so the files can be imported again, and clears the opening balance. The account itself stays.`) && reset.mutate()
              }
            >
              Reset account
            </Button>
            <p className="mt-1 text-xs text-muted">Deletes all its transactions so you can import from scratch.</p>
          </div>
        )}
      </form>
    </Dialog>
  );
}
