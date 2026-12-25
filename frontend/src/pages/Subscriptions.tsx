import { useMutation } from "@tanstack/react-query";
import { BellRing, Check, FileText, Repeat, ScanSearch, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { CancelLetter } from "@/components/CancelLetter";
import { CurrencyNote } from "@/components/CurrencyNote";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, Empty, ErrorNote, Field, Initials, Input, Money, PageHeader, Sheet, Skeleton } from "@/components/ui";
import { patch, post } from "@/lib/api";
import { useTotal } from "@/lib/currencies";
import { cx, date, money, relDays, toNum } from "@/lib/format";
import { useLedgerRefresh, useSubscriptions } from "@/lib/queries";
import type { Subscription } from "@/lib/types";

const INTERVAL: Record<string, string> = { week: "weekly", month: "monthly", quarter: "quarterly", halfyear: "every 6 months", year: "yearly" };

export default function Subscriptions() {
  const { data, isPending } = useSubscriptions();
  const params = useParams();
  const navigate = useNavigate();
  const [openId, setOpenId] = useState<number | null>(params.id ? Number(params.id) : null);
  useEffect(() => {
    setOpenId(params.id ? Number(params.id) : null);
  }, [params.id]);
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) => patch(`/subscriptions/${id}`, { status }),
    onSuccess: refresh,
    onError: toast.error,
  });
  const detect = useMutation({
    mutationFn: () => post<Subscription[]>("/subscriptions/detect"),
    onSuccess: (r) => (refresh(), toast.ok(r.length ? `Found ${r.length} new` : "Nothing new found")),
  });

  const active = (data ?? []).filter((s) => s.status === "active");
  const detected = (data ?? []).filter((s) => s.status === "detected");
  const past = (data ?? []).filter((s) => s.status === "cancelled");
  const { sum: monthly, missing } = useTotal(active.map((s) => [s.monthly_cost, s.currency]));
  const open = data?.find((s) => s.id === openId) ?? null;

  return (
    <div>
      <PageHeader
        title="Subscriptions"
        subtitle={active.length ? <>Recurring payments cost you about <Money value={monthly} className="font-medium text-ink" /> a month, <Money value={monthly * 12} className="font-medium text-ink" /> a year.</> : "Contracts and recurring payments, found automatically."}
        actions={<Button icon={ScanSearch} loading={detect.isPending} onClick={() => detect.mutate()}>Scan again</Button>}
      />
      <CurrencyNote missing={missing} className="-mt-3 mb-5" />
      {isPending ? (
        <Skeleton className="h-64" />
      ) : !data?.length ? (
        <Card>
          <Empty icon={Repeat} title="No recurring payments found yet">
            Tallied spots them once it has seen a few payments to the same payee at a regular interval.
          </Empty>
        </Card>
      ) : (
        <div className="space-y-6">
          {detected.length > 0 && (
            <Card className="border-accent/30">
              <CardHeader title={`${detected.length} new recurring payment${detected.length === 1 ? "" : "s"} found`} subtitle="Confirm the ones that are real subscriptions or contracts." />
              <ul className="divide-y divide-line/60 pb-2">
                {detected.map((s) => (
                  <li key={s.id} className="flex items-center gap-3 px-5 py-3">
                    <Initials name={s.name} />
                    <button className="min-w-0 flex-1 text-left" onClick={() => navigate(`/subscriptions/${s.id}`)}>
                      <span className="block truncate text-sm font-medium">{s.name}</span>
                      <span className="block text-xs text-muted">
                        {money(s.amount_max, s.currency)} {INTERVAL[s.interval] ?? s.interval} · {s.evidence.count ?? "?"} payments
                      </span>
                    </button>
                    <Button size="sm" variant="ghost" icon={X} aria-label="Not a subscription" onClick={() => setStatus.mutate({ id: s.id, status: "dismissed" })} />
                    <Button size="sm" variant="primary" icon={Check} onClick={() => setStatus.mutate({ id: s.id, status: "active" })}>
                      Confirm
                    </Button>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <SubList title="Active" subs={active} onOpen={(id) => navigate(`/subscriptions/${id}`)} />
          {past.length > 0 && <SubList title="Cancelled" subs={past} onOpen={(id) => navigate(`/subscriptions/${id}`)} muted />}
        </div>
      )}
      <SubSheet sub={open} onClose={() => navigate("/subscriptions")} />
    </div>
  );
}

function SubList({ title, subs, onOpen, muted }: { title: string; subs: Subscription[]; onOpen: (id: number) => void; muted?: boolean }) {
  if (!subs.length) return null;
  return (
    <Card>
      <CardHeader title={title} />
      <ul className="divide-y divide-line/60 pb-2">
        {subs.map((s) => {
          const priceChanged = toNum(s.amount_min) !== toNum(s.amount_max);
          return (
            <li key={s.id}>
              <button onClick={() => onOpen(s.id)} className={cx("flex w-full items-center gap-3 px-5 py-3 text-left transition hover:bg-surface-2", muted && "opacity-60")}>
                <Initials name={s.name} />
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2 truncate text-sm font-medium">
                    {s.name}
                    {priceChanged && <Badge tone="warn">price changed</Badge>}
                    {s.cancellation_deadline && <Badge tone="accent"><BellRing className="size-3" /> cancel by {date(s.cancellation_deadline)}</Badge>}
                  </span>
                  <span className="block text-xs text-muted">
                    {INTERVAL[s.interval] ?? s.interval}
                    {s.next_date && !muted && <> · due {relDays(s.next_date)}</>}
                  </span>
                </span>
                <span className="text-right">
                  <Money value={s.amount_max} currency={s.currency} className="block text-sm font-semibold" />
                  {s.interval !== "month" && s.monthly_cost && <span className="text-[11px] text-faint">{money(s.monthly_cost, s.currency)}/mo</span>}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

function SubSheet({ sub, onClose }: { sub: Subscription | null; onClose: () => void }) {
  const [f, setF] = useState({ notice_period_days: "", contract_end: "", notes: "" });
  const [letter, setLetter] = useState(false);
  useEffect(() => {
    if (sub) setF({ notice_period_days: sub.notice_period_days?.toString() ?? "", contract_end: sub.contract_end ?? "", notes: sub.notes });
  }, [sub]);
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => patch(`/subscriptions/${sub!.id}`, body),
    onSuccess: () => (refresh(), toast.ok("Saved")),
  });
  return (
    <Sheet open={!!sub} onClose={onClose} title={<span className="font-semibold">{sub?.name}</span>}>
      {sub && (
        <div className="space-y-6">
          <div className="text-center">
            <Money value={sub.amount_max} currency={sub.currency} className="font-display text-5xl" />
            <p className="mt-1 text-sm text-muted">{INTERVAL[sub.interval] ?? sub.interval}{sub.monthly_cost && sub.interval !== "month" && <> · {money(sub.monthly_cost, sub.currency)} a month</>}</p>
          </div>
          <div className="grid grid-cols-2 gap-3 text-sm">
            <div className="rounded-2xl bg-surface-2 p-3"><div className="text-xs text-muted">Last paid</div>{date(sub.last_date, "long")}</div>
            <div className="rounded-2xl bg-surface-2 p-3"><div className="text-xs text-muted">Next expected</div>{date(sub.next_date, "long")}</div>
            <div className="rounded-2xl bg-surface-2 p-3"><div className="text-xs text-muted">Payments seen</div>{sub.evidence.count ?? "–"} since {date(sub.evidence.first_date, "short")}</div>
            <div className="rounded-2xl bg-surface-2 p-3"><div className="text-xs text-muted">Price range</div>{money(sub.amount_min, sub.currency)} – {money(sub.amount_max, sub.currency)}</div>
          </div>
          {sub.evidence.last_amounts && (
            <div>
              <div className="mb-2 text-[13px] font-medium text-muted">Recent amounts</div>
              <div className="flex h-16 items-end gap-1">
                {sub.evidence.last_amounts.map((a, i) => {
                  const max = Math.max(...sub.evidence.last_amounts!.map(Number));
                  return <div key={i} className="flex-1 rounded-t bg-accent/60" style={{ height: `${(Number(a) / max) * 100}%` }} title={money(a, sub.currency)} />;
                })}
              </div>
            </div>
          )}
          <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), save.mutate({ notice_period_days: f.notice_period_days ? Number(f.notice_period_days) : null, contract_end: f.contract_end || null, notes: f.notes }))}>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Notice period (days)"><Input inputMode="numeric" value={f.notice_period_days} onChange={(e) => setF({ ...f, notice_period_days: e.target.value })} placeholder="30" /></Field>
              <Field label="Contract ends"><Input type="date" value={f.contract_end} onChange={(e) => setF({ ...f, contract_end: e.target.value })} /></Field>
            </div>
            <p className="text-xs text-faint">With both set, Tallied reminds you before the cancellation deadline.</p>
            <Field label="Notes"><Input value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} /></Field>
            <ErrorNote error={save.error} />
            <Button variant="primary" className="w-full" type="submit" loading={save.isPending}>Save</Button>
          </form>
          <div className="flex flex-wrap gap-2">
            {sub.status !== "active" && <Button icon={Check} onClick={() => save.mutate({ status: "active" })}>Mark active</Button>}
            {sub.status !== "cancelled" && <Button icon={FileText} onClick={() => setLetter(true)}>Cancellation letter</Button>}
            {sub.status !== "cancelled" && <Button onClick={() => save.mutate({ status: "cancelled" })}>I cancelled it</Button>}
            {sub.status !== "dismissed" && <Button variant="ghost" onClick={() => (save.mutate({ status: "dismissed" }), onClose())}>Not a subscription</Button>}
          </div>
          <Link to={`/transactions?q=subscription:${sub.id}`} className="block text-sm text-accent hover:underline">See all payments →</Link>
          {letter && <CancelLetter sub={sub} open onClose={() => setLetter(false)} />}
        </div>
      )}
    </Sheet>
  );
}
