import { useQuery } from "@tanstack/react-query";
import { ArrowLeftRight, Plus, Search, Split as SplitIcon, Trash2, Undo2, Unlink, X } from "lucide-react";
import { useState } from "react";
import { get } from "@/lib/api";
import { amountInput, counterparty, cx, date, money, parseAmount, signedAmount, toNum } from "@/lib/format";
import { categoryIndex, useCategories, useLink, useSplit, useUpdateSplit } from "@/lib/queries";
import { complete, counterpart, left, linkable, ownAccount, partText } from "@/lib/splits";
import type { Group, RefundRef, Split } from "@/lib/types";
import { useToast } from "./toast";
import { CategoryPicker, TagEditor } from "./TxFields";
import { Button, CategoryDot, ErrorNote, Input, Spinner } from "./ui";

type Draft = {
  key: number;
  id?: number;
  amount: string;
  text: string;
  category: { id?: number; name?: string } | null;
  tags: string[];
};

/** Divide a transaction into parts. Its own amount stays as booked. */
export function SplitEditor({ group, onDone }: { group: Group; onDone: (g?: Group) => void }) {
  const { data: cats } = useCategories();
  const idx = categoryIndex(cats);
  const split = useSplit();
  const toast = useToast();
  const first = group.splits[0]!;
  const total = first.group_total;
  const [next, setNext] = useState(1);
  const [picking, setPicking] = useState<number | null>(null);
  const [parts, setParts] = useState<Draft[]>(() => {
    const have: Draft[] = group.splits.map((s) => ({
      key: -s.id,
      id: s.id,
      amount: group.splits.length > 1 ? amountInput(s.amount) : "",
      text: partText(s) === (group.title ?? s.description) ? "" : partText(s),
      category: s.category ? { id: s.category.id } : null,
      tags: s.tags.map((t) => t.name),
    }));
    return have.length > 1 ? have : [...have, { key: 0, amount: "", text: "", category: null, tags: [] }];
  });
  const amounts = parts.map((p) => parseAmount(p.amount));
  const rest = left(total, amounts);
  const set = (i: number, change: Partial<Draft>) => setParts((ps) => ps.map((p, j) => (j === i ? { ...p, ...change } : p)));
  const setAmount = (i: number, amount: string) => {
    const other = counterpart(total, parts.map((p, j) => parseAmount(j === i ? amount : p.amount)), i);
    setParts((ps) => ps.map((p, j) => (j === i ? { ...p, amount } : other !== null ? { ...p, amount: amountInput(other) } : p)));
  };
  const save = (body: Record<string, unknown>[], msg: string) =>
    split.mutate({ id: first.id, parts: body }, { onSuccess: (g) => (toast.ok(msg), onDone(g)) });
  const submit = () =>
    save(
      parts.map((p, i) => ({
        ...(p.id ? { id: p.id } : {}),
        amount: amounts[i],
        // Left empty, a part keeps the bank's text.
        description: p.text.trim() || (group.title ?? first.description),
        ...(p.category?.name ? { category_name: p.category.name } : { category_id: p.category?.id ?? null }),
        tags: p.tags,
      })),
      "Split saved",
    );

  return (
    <div className="space-y-3 rounded-2xl border border-line p-3">
      <div className="flex items-center justify-between text-sm">
        <span className="font-medium">Split {money(total, first.currency)} into</span>
        <span className={cx("num text-xs", rest === 0 ? "text-pos" : "text-warn")} aria-live="polite">
          {rest === 0 ? "adds up" : rest > 0 ? `${money(rest, first.currency)} left` : `${money(-rest, first.currency)} too much`}
        </span>
      </div>
      {parts.map((p, i) => {
        const cat = p.category?.id ? idx.byId.get(p.category.id) : undefined;
        const top = idx.top(cat);
        return (
          <div key={p.key} className="space-y-2 rounded-xl bg-surface-2/60 p-2">
            <div className="flex gap-2">
              <div className="w-28 shrink-0">
                <Input
                  aria-label={`Amount of part ${i + 1}`}
                  inputMode="decimal"
                  placeholder="0,00"
                  autoFocus={i === 0}
                  value={p.amount}
                  onChange={(e) => setAmount(i, e.target.value)}
                  className="num text-right"
                />
              </div>
              <Input aria-label={`What part ${i + 1} is for`} placeholder="What for? (optional)" value={p.text} onChange={(e) => set(i, { text: e.target.value })} />
              {parts.length > 2 && (
                <button aria-label={`Remove part ${i + 1}`} onClick={() => setParts(parts.filter((_, j) => j !== i))} className="px-1 text-faint hover:text-neg">
                  <Trash2 className="size-4" />
                </button>
              )}
            </div>
            <button
              onClick={() => setPicking(picking === p.key ? null : p.key)}
              className="flex w-full items-center gap-2 rounded-xl border border-line bg-surface px-2 py-1.5 text-left text-sm hover:border-accent"
            >
              {cat ? <CategoryDot size="sm" icon={cat.icon ?? top?.icon} color={cat.color ?? top?.color} /> : null}
              {cat ? idx.fullName(cat) : (p.category?.name ?? <span className="text-warn">Choose a category…</span>)}
            </button>
            {picking === p.key && (
              <CategoryPicker autoFocus value={p.category?.id ?? null} onPick={(c) => (set(i, { category: c }), setPicking(null))} />
            )}
            <TagEditor tags={p.tags} onChange={(tags) => set(i, { tags })} />
          </div>
        );
      })}
      <ErrorNote error={split.error} />
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          variant="ghost"
          icon={Plus}
          onClick={() => {
            setParts([...parts, { key: next, amount: rest > 0 ? amountInput(rest) : "", text: "", category: null, tags: [] }]);
            setNext(next + 1);
          }}
        >
          Add part
        </Button>
        {group.splits.length > 1 && (
          <Button size="sm" variant="ghost" icon={Undo2} onClick={() => save([{ id: first.id, amount: total }], "Split removed")}>
            Undo split
          </Button>
        )}
        <div className="flex-1" />
        <Button size="sm" variant="ghost" onClick={() => onDone()}>
          Cancel
        </Button>
        <Button size="sm" variant="primary" loading={split.isPending} disabled={!complete(total, amounts)} onClick={submit}>
          Save split
        </Button>
      </div>
    </div>
  );
}

/** The parts of a split transaction; the chosen one is shown below. */
export function PartList({ group, current, onPick, onEdit }: { group: Group; current: number; onPick: (id: number) => void; onEdit: () => void }) {
  const { data: cats } = useCategories();
  const idx = categoryIndex(cats);
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between">
        <span className="text-[13px] font-medium text-muted">Split into {group.splits.length} parts</span>
        <button onClick={onEdit} className="flex items-center gap-1 text-xs text-accent hover:underline">
          <SplitIcon className="size-3" /> Change split
        </button>
      </div>
      <div className="divide-y divide-line overflow-hidden rounded-2xl border border-line">
        {group.splits.map((p) => {
          const top = p.category ? idx.top(idx.byId.get(p.category.id)) : undefined;
          return (
            <button
              key={p.id}
              aria-pressed={p.id === current}
              onClick={() => onPick(p.id)}
              className={cx("flex w-full items-center gap-3 px-3 py-2 text-left text-sm", p.id === current ? "bg-accent-soft" : "hover:bg-surface-2")}
            >
              {p.category ? <CategoryDot size="sm" icon={p.category.icon ?? top?.icon} color={p.category.color ?? top?.color} /> : null}
              <span className="min-w-0 flex-1 truncate">
                {partText(p) || p.category?.name || <span className="text-warn">Uncategorised</span>}
                {toNum(p.refunded) > 0 && <span className="text-xs text-muted"> · {money(p.refunded, p.currency)} refunded</span>}
              </span>
              <span className="num font-medium">{money(p.amount, p.currency)}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

function RefundRow({ r, onRemove }: { r: RefundRef; onRemove: () => void }) {
  return (
    <div className="flex items-center gap-3 px-3 py-2 text-sm">
      <span className="min-w-0 flex-1 truncate">
        {r.payee} <span className="text-xs text-faint">{date(r.date)}</span>
      </span>
      <span className="num font-medium">{money(r.amount, r.currency)}</span>
      <button aria-label="Remove refund" onClick={onRemove} className="text-faint hover:text-neg">
        <X className="size-4" />
      </button>
    </div>
  );
}

/** Link money that came back to the expense it was for, from either side. */
export function Refunds({ s }: { s: Split }) {
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState("");
  const [q, setQ] = useState("");
  const update = useUpdateSplit();
  const toast = useToast();
  const expense = s.type === "withdrawal";
  const open = toNum(s.amount) - toNum(s.refunded);
  const candidates = useQuery({
    queryKey: ["transactions", "refund-candidates", s.id, q],
    queryFn: () => get<Split[]>(`/transactions/${s.id}/refund-candidates`, { q }),
    enabled: adding,
  });
  if (!expense && s.type !== "deposit") return null;
  const link = (refund: number, of: number | null, msg: string) =>
    update.mutate({ id: refund, refund_of_id: of }, { onSuccess: () => (toast.ok(msg), setAdding(false)), onError: toast.error });
  const linked = expense ? s.refunds : s.refund_of ? [s.refund_of] : [];
  const canAdd = expense ? open > 0 : !s.refund_of;
  return (
    <div>
      <span className="mb-1.5 block text-[13px] font-medium text-muted">{expense ? "Refunds" : "Refund for"}</span>
      {linked.length > 0 && (
        <div className="mb-2 divide-y divide-line rounded-2xl border border-line">
          {linked.map((r) => (
            <RefundRow key={r.id} r={r} onRemove={() => link(expense ? r.id : s.id, null, "Refund removed")} />
          ))}
          {expense && (
            <div className="flex justify-between px-3 py-2 text-sm text-muted">
              <span>Counts as spent</span>
              <span className="num font-medium text-ink">{money(open, s.currency)}</span>
            </div>
          )}
        </div>
      )}
      {!expense && s.refund_of && <p className="text-xs text-faint">Lowers that expense instead of counting as income.</p>}
      {canAdd && !adding && (
        <Button size="sm" icon={Undo2} onClick={() => setAdding(true)}>
          {expense ? "Add a refund" : "This is a refund"}
        </Button>
      )}
      {canAdd && adding && (
        <div className="rounded-2xl border border-line p-2">
          <form className="mb-1 flex gap-2" onSubmit={(e) => (e.preventDefault(), setQ(draft.trim()))}>
            <Input autoFocus value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={expense ? "Who paid you back?" : "What was it for?"} />
            <Button type="submit" icon={Search} aria-label="Search" />
            <Button variant="ghost" type="button" icon={X} aria-label="Cancel" onClick={() => setAdding(false)} />
          </form>
          <ErrorNote error={candidates.error} />
          {candidates.isPending ? (
            <div className="flex justify-center py-4">
              <Spinner />
            </div>
          ) : (
            <div className="max-h-64 overflow-y-auto">
              {candidates.data?.map((c) => (
                <button
                  key={c.id}
                  onClick={() => link(expense ? c.id : s.id, expense ? s.id : c.id, "Refund linked")}
                  className="flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left text-sm hover:bg-surface-2"
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{counterparty(c)}</span>
                    <span className="block truncate text-xs text-faint">
                      {[date(c.date), c.category?.name, c.group_parts > 1 ? partText(c) || "part of a split" : c.description].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                  <span className="num font-medium">{money(c.amount, c.currency)}</span>
                </button>
              ))}
              {candidates.data && !candidates.data.length && <p className="p-2 text-sm text-muted">Nothing fits.</p>}
            </div>
          )}
          <p className="px-2 pt-1 text-xs text-faint">
            {expense
              ? `Payments up to ${money(open, s.currency)}. If you got more than that, split the incoming payment first.`
              : `Expenses with at least ${money(s.amount, s.currency)} left. If this payment covers several, split it first.`}
          </p>
        </div>
      )}
    </div>
  );
}

/** The two sides of a transfer, each a booking of its own account: open the other one, undo
 *  the link, or choose the other one by hand. */
export function LinkedBooking({ s, onOpen }: { s: Split; onOpen: (id: number) => void }) {
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState("");
  const [q, setQ] = useState("");
  const link = useLink();
  const toast = useToast();
  const candidates = useQuery({
    queryKey: ["transactions", "link-candidates", s.id, q],
    queryFn: () => get<Split[]>(`/transactions/${s.id}/link-candidates`, { q }),
    enabled: adding,
  });
  const other = s.linked;
  if (!linkable(s)) return null;
  const save = (id: number | null, msg: string) =>
    link.mutate({ id: s.id, other: id }, { onSuccess: () => (toast.ok(msg), setAdding(false)), onError: toast.error });
  return (
    <div>
      <span className="mb-1.5 block text-[13px] font-medium text-muted">{s.type === "transfer" ? "Other side of this transfer" : "Transfer"}</span>
      {other ? (
        <>
          <div className="flex items-center gap-1 rounded-2xl border border-line pr-2">
            <button onClick={() => onOpen(other.id)} className="flex min-w-0 flex-1 items-center gap-3 rounded-2xl px-3 py-2 text-left text-sm hover:bg-surface-2">
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{other.account}</span>
                <span className="block truncate text-xs text-faint">{[date(other.date), other.description].filter(Boolean).join(" · ")}</span>
              </span>
              <span className={cx("num font-medium", s.side === "source" ? "text-pos-dim" : "text-neg-dim")}>
                {money(s.side === "source" ? Number(other.amount) : -Number(other.amount), other.currency, { sign: true })}
              </span>
            </button>
            <Button size="sm" variant="ghost" icon={Unlink} loading={link.isPending} onClick={() => save(null, "Unlinked")}>
              Unlink
            </Button>
          </div>
          <p className="mt-1 text-xs text-faint">Neither counts as income or spending. Unlinked, both do.</p>
        </>
      ) : adding ? (
        <div className="rounded-2xl border border-line p-2">
          <form className="mb-1 flex gap-2" onSubmit={(e) => (e.preventDefault(), setQ(draft.trim()))}>
            <Input autoFocus value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Search the other account's transactions" />
            <Button type="submit" icon={Search} aria-label="Search" />
            <Button variant="ghost" type="button" icon={X} aria-label="Cancel" onClick={() => setAdding(false)} />
          </form>
          <ErrorNote error={candidates.error} />
          {candidates.isPending ? (
            <div className="flex justify-center py-4">
              <Spinner />
            </div>
          ) : (
            <div className="max-h-64 overflow-y-auto">
              {candidates.data?.map((c) => (
                <button key={c.id} onClick={() => save(c.id, "Linked as a transfer")} className="flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left text-sm hover:bg-surface-2">
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{counterparty(c)}</span>
                    <span className="block truncate text-xs text-faint">{[date(c.date), ownAccount(c), c.description].filter(Boolean).join(" · ")}</span>
                  </span>
                  <span className="num font-medium">{money(signedAmount(c), c.currency, { sign: c.type !== "transfer" || !!c.side })}</span>
                </button>
              ))}
              {candidates.data && !candidates.data.length && <p className="p-2 text-sm text-muted">Nothing fits.</p>}
            </div>
          )}
          <p className="px-2 pt-1 text-xs text-faint">Both transactions stay, each in its own account, and no longer count as income or spending.</p>
        </div>
      ) : (
        <Button size="sm" icon={ArrowLeftRight} onClick={() => setAdding(true)}>
          {s.type === "transfer" ? "Link the other booking" : "Link as a transfer"}
        </Button>
      )}
    </div>
  );
}
