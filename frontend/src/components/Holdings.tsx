import { useMutation, useQuery } from "@tanstack/react-query";
import { LineChart, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { BalanceArea } from "@/components/charts";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, Dialog, Empty, ErrorNote, IconButton, Input, Money, Skeleton } from "@/components/ui";
import { get, put } from "@/lib/api";
import { count, cx, date, money, parseAmount, toNum } from "@/lib/format";
import { useLedgerRefresh } from "@/lib/queries";
import type { Account, Holdings as HoldingsData, Position } from "@/lib/types";

/** Gain against the purchase price, when the bank's numbers allow it (not for bonds quoted in %). */
function gain(p: Position): number | null {
  const qty = toNum(p.quantity);
  if (p.acquisition_price == null || p.price == null || !qty) return null;
  const value = toNum(p.market_value);
  if (Math.abs(toNum(p.price) * qty - value) > Math.max(0.01, value * 0.01)) return null;
  return value - toNum(p.acquisition_price) * qty;
}

/** Securities in a depot: the latest snapshot, its value over time, and a hand-entry form. */
export function Holdings({ account }: { account: Account }) {
  const { data } = useQuery({
    queryKey: ["accounts", account.id, "holdings"],
    queryFn: () => get<HoldingsData>(`/accounts/${account.id}/holdings`),
  });
  const [editing, setEditing] = useState(false);
  const total = toNum(data?.total);
  const gains = (data?.positions ?? []).map(gain);
  const totalGain = gains.length && gains.every((g) => g != null) ? gains.reduce((a, g) => a + (g ?? 0), 0) : null;

  return (
    <Card>
      <CardHeader
        title="Holdings"
        subtitle={
          totalGain != null ? (
            <>
              <span className={cx("num font-medium", totalGain >= 0 ? "text-pos" : "text-neg")}>{money(totalGain, account.currency, { sign: true })}</span> on the purchase price
            </>
          ) : data?.valuation_date ? (
            `Valued ${date(data.valuation_date, "long")}`
          ) : (
            "Securities in this depot"
          )
        }
        action={<Button size="sm" onClick={() => setEditing(true)}>{data?.positions.length ? "Update" : "Add holdings"}</Button>}
      />
      {!data ? (
        <Skeleton className="mx-5 mb-5 h-40" />
      ) : !data.positions.length ? (
        <Empty icon={LineChart} title="No holdings yet" action={<Button onClick={() => setEditing(true)}>Enter them</Button>}>
          Banks with FinTS depot access fill this in on every sync. Otherwise enter what your broker shows; the depot then counts at market value.
        </Empty>
      ) : (
        <>
          {data.history.length > 1 && (
            <div className="px-3">
              <BalanceArea id={`depot-${account.id}`} color={account.color ?? undefined} height={180} data={data.history.map((p) => ({ date: p.date, value: toNum(p.value) }))} />
            </div>
          )}
          <ul className="divide-y divide-line/60 px-5 pb-3">
            {data.positions.map((p) => {
              const g = gain(p);
              const share = total ? (toNum(p.market_value) / total) * 100 : 0;
              return (
                <li key={p.id} className="flex items-center gap-3 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium">{p.name}</div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted">
                      {p.isin && <span className="font-mono">{p.isin}</span>}
                      <span>{count(toNum(p.quantity))} ×</span>
                      {p.price != null && <span>at {money(p.price, p.currency)}</span>}
                    </div>
                  </div>
                  <div className="text-right">
                    <Money value={p.market_value} currency={account.currency} className="font-medium" />
                    <div className="mt-0.5 flex items-center justify-end gap-2 text-xs">
                      {g != null && <span className={cx("num", g >= 0 ? "text-pos" : "text-neg")}>{money(g, account.currency, { sign: true })}</span>}
                      <span className="num text-faint">{share.toFixed(share < 10 ? 1 : 0)} %</span>
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
          <div className="flex items-center justify-between border-t border-line/60 px-5 py-3 text-sm">
            <span className="text-muted">
              {data.positions.length} {data.positions.length === 1 ? "position" : "positions"}
              {data.positions[0]?.source === "fints" && <Badge className="ml-2">from the bank</Badge>}
            </span>
            <Money value={total} currency={account.currency} className="font-semibold" />
          </div>
        </>
      )}
      {editing && <HoldingsDialog account={account} current={data?.positions ?? []} onClose={() => setEditing(false)} />}
    </Card>
  );
}

type Row = { name: string; isin: string; quantity: string; market_value: string };

function HoldingsDialog({ account, current, onClose }: { account: Account; current: Position[]; onClose: () => void }) {
  const today = new Date().toLocaleDateString("sv-SE");
  const [day, setDay] = useState(today);
  const [rows, setRows] = useState<Row[]>(
    current.length
      ? current.map((p) => ({ name: p.name, isin: p.isin, quantity: String(toNum(p.quantity)), market_value: String(toNum(p.market_value)) }))
      : [{ name: "", isin: "", quantity: "", market_value: "" }],
  );
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () =>
      put(`/accounts/${account.id}/holdings`, {
        valuation_date: day,
        positions: rows
          .filter((r) => r.name.trim() || r.isin.trim())
          .map((r) => ({ name: r.name.trim(), isin: r.isin.trim(), quantity: parseAmount(r.quantity) || "0", market_value: parseAmount(r.market_value) || "0" })),
      }),
    onSuccess: () => (refresh(), toast.ok("Holdings saved"), onClose()),
  });
  const set = (i: number, k: keyof Row, v: string) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <Dialog open onClose={onClose} title="Holdings" wide>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <p className="text-sm text-muted">
          What the depot holds on one day, as your broker shows it. Saving replaces that day's list; the depot is then valued at the total.
        </p>
        <label className="flex items-center gap-3 text-sm">
          <span className="text-muted">Valued on</span>
          <Input type="date" max={today} value={day} onChange={(e) => setDay(e.target.value)} className="w-auto" />
        </label>
        <div className="space-y-2">
          <div className="hidden grid-cols-[1fr_9rem_6rem_7rem_2rem] gap-2 px-1 text-xs text-muted sm:grid">
            <span>Name</span><span>ISIN</span><span>Quantity</span><span>Value (EUR)</span><span />
          </div>
          {rows.map((r, i) => (
            <div key={i} className="grid grid-cols-2 gap-2 sm:grid-cols-[1fr_9rem_6rem_7rem_2rem]">
              <Input aria-label="Name" placeholder="Name" value={r.name} onChange={(e) => set(i, "name", e.target.value)} className="col-span-2 sm:col-span-1" />
              <Input aria-label="ISIN" placeholder="ISIN" value={r.isin} maxLength={12} onChange={(e) => set(i, "isin", e.target.value.toUpperCase())} className="font-mono" />
              <Input aria-label="Quantity" placeholder="Qty" inputMode="decimal" value={r.quantity} onChange={(e) => set(i, "quantity", e.target.value)} />
              <Input aria-label="Value" placeholder="Value" inputMode="decimal" required={!!(r.name || r.isin)} value={r.market_value} onChange={(e) => set(i, "market_value", e.target.value)} />
              <IconButton type="button" icon={Trash2} label="Remove" onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))} />
            </div>
          ))}
          <Button type="button" size="sm" icon={Plus} onClick={() => setRows((rs) => [...rs, { name: "", isin: "", quantity: "", market_value: "" }])}>
            Add a position
          </Button>
        </div>
        <ErrorNote error={save.error} />
        <Button variant="primary" className="w-full" type="submit" loading={save.isPending}>Save</Button>
      </form>
    </Dialog>
  );
}
