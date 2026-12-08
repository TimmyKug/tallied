import { useQuery } from "@tanstack/react-query";
import { Check, Clock, Lock, Sparkles, Trash2, Unlock, Wand2, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { get, post } from "@/lib/api";
import { counterparty, cx, date, money, signedAmount } from "@/lib/format";
import { categoryIndex, useCategories, useDeleteSplit, useLedgerRefresh, useMeta, useUpdateSplit } from "@/lib/queries";
import type { Category, Group } from "@/lib/types";
import { Documents } from "./Documents";
import { useToast } from "./toast";
import { Badge, Button, CategoryDot, Sheet, Spinner } from "./ui";

/** Searchable category list. Typing a new "Parent / Child" name offers to create it. */
export function CategoryPicker({
  value,
  onPick,
  autoFocus,
}: {
  value: number | null;
  onPick: (c: { id?: number; name?: string } | null) => void;
  autoFocus?: boolean;
}) {
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const [q, setQ] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (autoFocus) input.current?.focus();
  }, [autoFocus]);
  const needle = q.trim().toLowerCase();
  const list = idx.sorted.filter((c) => !needle || idx.fullName(c).toLowerCase().includes(needle));
  const exact = list.some((c) => idx.fullName(c).toLowerCase() === needle || c.name.toLowerCase() === needle);
  const top = (c: Category) => idx.top(c) ?? c;
  return (
    <div>
      <input
        ref={input}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            if (list[0]) onPick({ id: list[0].id });
            else if (needle) onPick({ name: q.trim() });
          }
        }}
        placeholder="Find a category…"
        className="mb-2 h-10 w-full rounded-xl border border-line bg-surface-2 px-3 text-sm outline-none focus:border-accent"
      />
      <ul className="max-h-72 overflow-y-auto">
        {value !== null && !needle && (
          <li>
            <button onClick={() => onPick(null)} className="flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left text-sm text-muted hover:bg-surface-2">
              <span className="inline-flex size-7 items-center justify-center rounded-lg bg-surface-3">
                <X className="size-3.5" />
              </span>
              No category
            </button>
          </li>
        )}
        {list.map((c) => (
          <li key={c.id}>
            <button
              onClick={() => onPick({ id: c.id })}
              className={cx("flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left text-sm hover:bg-surface-2", c.id === value && "bg-accent-soft")}
            >
              <CategoryDot size="sm" icon={top(c).icon} color={top(c).color} />
              <span className={c.parent_id ? "" : "font-medium"}>
                {c.parent_id ? (
                  <>
                    <span className="text-faint">{idx.byId.get(c.parent_id)?.name} / </span>
                    {c.name}
                  </>
                ) : (
                  c.name
                )}
              </span>
              {c.id === value && <Check className="ml-auto size-4 text-accent" />}
            </button>
          </li>
        ))}
        {needle && !exact && (
          <li>
            <button onClick={() => onPick({ name: q.trim() })} className="flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left text-sm text-accent hover:bg-surface-2">
              <Sparkles className="size-4" /> Create “{q.trim()}”
            </button>
          </li>
        )}
      </ul>
    </div>
  );
}

function TagEditor({ tags, onChange }: { tags: string[]; onChange: (t: string[]) => void }) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const t = draft.trim().replace(/^#/, "");
    if (t && !tags.includes(t)) onChange([...tags, t]);
    setDraft("");
  };
  return (
    <div className="flex min-h-10 flex-wrap items-center gap-1.5 rounded-xl border border-line bg-surface-2 px-2 py-1.5">
      {tags.map((t) => (
        <span key={t} className="inline-flex items-center gap-1 rounded-lg bg-surface-3 px-2 py-0.5 text-xs">
          #{t}
          <button aria-label={`Remove ${t}`} onClick={() => onChange(tags.filter((x) => x !== t))} className="text-faint hover:text-ink">
            <X className="size-3" />
          </button>
        </span>
      ))}
      <input
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === ",") {
            e.preventDefault();
            add();
          } else if (e.key === "Backspace" && !draft && tags.length) onChange(tags.slice(0, -1));
        }}
        onBlur={add}
        placeholder={tags.length ? "" : "Add tags…"}
        className="min-w-20 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-faint"
      />
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-2 text-sm">
      <span className="shrink-0 text-muted">{label}</span>
      <span className="min-w-0 text-right break-words">{children}</span>
    </div>
  );
}

function by(source: string | undefined) {
  if (!source) return null;
  if (source === "user") return "you";
  if (source.startsWith("rule:")) return "a rule";
  if (source === "memory") return "category memory";
  if (source === "ml") return "auto-categorisation";
  if (source === "known") return "known merchant";
  if (source.startsWith("token:")) return source.slice(6);
  if (source.startsWith("import:")) return "the bank";
  return source;
}

export function TxSheet({ id, onClose }: { id: number | null; onClose: () => void }) {
  const { data: group, isPending } = useQuery({
    queryKey: ["transactions", "one", id],
    queryFn: () => get<Group>(`/transactions/${id}`),
    enabled: id !== null,
  });
  const s = group?.splits.find((x) => x.id === id);
  const update = useUpdateSplit();
  const del = useDeleteSplit();
  const toast = useToast();
  const navigate = useNavigate();
  const [picking, setPicking] = useState(false);
  const [notes, setNotes] = useState("");
  const meta = useMeta().data;
  // After a category is set by hand: other uncategorised payments from the same payee.
  const [offer, setOffer] = useState<{ ids: number[]; payee: string; categoryId: number; category: string } | null>(null);
  const [filing, setFiling] = useState(false);
  const refresh = useLedgerRefresh();
  useEffect(() => {
    setNotes(s?.notes ?? "");
    setPicking(false);
  }, [s?.id, s?.notes]);
  useEffect(() => {
    setOffer(null);
  }, [id]);

  const save = (body: Record<string, unknown>, msg?: string) =>
    update.mutate({ id: id!, ...body }, { onSuccess: () => msg && toast.ok(msg), onError: toast.error });

  const saveCategory = (body: Record<string, unknown>, msg: string) =>
    update.mutate(
      { id: id!, ...body },
      {
        onSuccess: async (g) => {
          toast.ok(msg);
          const cat = g.splits.find((x) => x.id === id)?.category;
          if (!cat) return;
          const sim = await get<{ payee: string | null; ids: number[] }>(`/transactions/${id}/similar`).catch(() => null);
          if (sim?.payee && sim.ids.length) setOffer({ ids: sim.ids, payee: sim.payee, categoryId: cat.id, category: cat.name });
        },
        onError: toast.error,
      },
    );

  const fileSimilar = async () => {
    if (!offer) return;
    setFiling(true);
    try {
      await post("/transactions/bulk", { ids: offer.ids, category_id: offer.categoryId });
      toast.ok(`Filed ${offer.ids.length} more under ${offer.category}`);
      setOffer(null);
      refresh();
    } catch (e) {
      toast.error(e as Error);
    } finally {
      setFiling(false);
    }
  };

  const amount = s ? signedAmount(s) : 0;
  const prov = s?.provenance?.category_id;
  const { data: cats } = useCategories();
  const suggestedId = s?.extra?.suggested_category_id as number | undefined;
  const catTop = s?.category ? categoryIndex(cats).top(cats?.find((c) => c.id === s.category!.id)) : undefined;
  const suggestion = suggestedId ? cats?.find((c) => c.id === suggestedId) : undefined;

  return (
    <Sheet
      open={id !== null}
      onClose={onClose}
      title={<span className="text-sm text-muted">{s ? date(s.date, "day") : "Transaction"}</span>}
    >
      {isPending || !s || !group ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : (
        <div className="space-y-6">
          <div className="text-center">
            <div className={cx("font-display num text-5xl", amount > 0 && s.type !== "transfer" && "text-pos")}>
              {money(amount, s.currency, { sign: s.type !== "transfer" })}
            </div>
            <div className="mt-2 text-base font-medium">{counterparty(s)}</div>
            <div className="mt-1 flex flex-wrap justify-center gap-1.5">
              <Badge>{s.type}</Badge>
              {s.pending && (
                <Badge tone="warn">
                  <Clock className="size-3" /> pending
                </Badge>
              )}
              {s.foreign_amount && <Badge>{money(s.foreign_amount, s.foreign_currency ?? "EUR")}</Badge>}
            </div>
          </div>

          {s.type !== "transfer" && (
            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <span className="text-[13px] font-medium text-muted">Category</span>
                {prov && (
                  <span className="flex items-center gap-1 text-xs text-faint">
                    {prov.locked ? <Lock className="size-3" /> : null}
                    set by {by(prov.by)}
                    {prov.locked && (
                      <button className="ml-1 text-accent hover:underline" onClick={() => save({ unlock: ["category_id"] }, "Automation may change it again")}>
                        <Unlock className="inline size-3" /> unlock
                      </button>
                    )}
                  </span>
                )}
              </div>
              {picking ? (
                <div className="rounded-2xl border border-line p-2">
                  <CategoryPicker
                    autoFocus
                    value={s.category_id}
                    onPick={(c) => {
                      setPicking(false);
                      if (c === null) save({ clear_category: true });
                      else if (c.id) saveCategory({ category_id: c.id }, "Category saved; future payments will follow");
                      else saveCategory({ category_name: c.name }, "Category created");
                    }}
                  />
                </div>
              ) : (
                <button onClick={() => setPicking(true)} className="flex w-full items-center gap-3 rounded-2xl border border-line bg-surface-2 p-3 text-left transition hover:border-accent">
                  {s.category ? (
                    <>
                      <CategoryDot icon={s.category.icon ?? catTop?.icon} color={s.category.color ?? catTop?.color} />
                      <span className="font-medium">{s.category.name}</span>
                    </>
                  ) : (
                    <span className="text-warn">Choose a category…</span>
                  )}
                </button>
              )}
              {!s.category && suggestion?.id && (
                <button onClick={() => saveCategory({ category_id: suggestion.id }, "Category saved")} className="mt-2 flex items-center gap-1.5 text-sm text-accent hover:underline">
                  <Sparkles className="size-4" /> Suggestion: {suggestion.name}
                </button>
              )}
              {offer && (
                <div className="mt-2 flex items-center gap-3 rounded-2xl bg-accent-soft p-3 text-sm">
                  <Wand2 className="size-4 shrink-0 text-accent" />
                  <span className="min-w-0 flex-1">
                    {offer.ids.length} more from <span className="font-medium">{offer.payee}</span> {offer.ids.length === 1 ? "has" : "have"} no category.
                  </span>
                  <Button size="sm" onClick={fileSimilar} loading={filing}>
                    File under {offer.category}
                  </Button>
                  <button aria-label="Dismiss" onClick={() => setOffer(null)} className="text-faint hover:text-ink">
                    <X className="size-4" />
                  </button>
                </div>
              )}
            </div>
          )}

          <div>
            <span className="mb-1.5 block text-[13px] font-medium text-muted">Tags</span>
            <TagEditor tags={s.tags.map((t) => t.name)} onChange={(tags) => save({ tags })} />
          </div>

          <div>
            <span className="mb-1.5 block text-[13px] font-medium text-muted">Notes</span>
            <textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              onBlur={() => notes !== s.notes && save({ notes }, "Note saved")}
              rows={2}
              placeholder="Anything to remember…"
              className="w-full resize-none rounded-xl border border-line bg-surface-2 px-3 py-2 text-sm outline-none focus:border-accent"
            />
          </div>

          <div className="divide-y divide-line rounded-2xl border border-line px-4">
            <Row label="Description">{s.description || "–"}</Row>
            <Row label="From">{s.source.name}</Row>
            <Row label="To">{s.destination.name}</Row>
            {s.counterparty_iban && <Row label="IBAN"><span className="font-mono text-xs">{s.counterparty_iban}</span></Row>}
            {s.value_date && s.value_date !== s.date && <Row label="Value date">{date(s.value_date, "long")}</Row>}
            {s.mandate_id && <Row label="Mandate"><span className="font-mono text-xs">{s.mandate_id}</span></Row>}
            {s.creditor_id && <Row label="Creditor ID"><span className="font-mono text-xs">{s.creditor_id}</span></Row>}
            {s.end_to_end_id && <Row label="Reference"><span className="font-mono text-xs">{s.end_to_end_id}</span></Row>}
            {typeof s.extra?.booking_text === "string" && <Row label="Bank text">{s.extra.booking_text}</Row>}
            <Row label="Added by">{by(group.created_by) ?? group.created_by}</Row>
          </div>

          {meta?.paperless_enabled && <Documents txId={s.id} />}

          <div className="flex flex-wrap gap-2">
            <Button
              icon={s.reviewed ? Check : undefined}
              variant={s.reviewed ? "secondary" : "primary"}
              onClick={() => save({ reviewed: !s.reviewed })}
            >
              {s.reviewed ? "Reviewed" : "Mark reviewed"}
            </Button>
            <Button icon={Wand2} onClick={() => navigate(`/rules?from=${s.id}`)}>
              Make a rule
            </Button>
            <Button
              icon={Trash2}
              variant="danger"
              className="ml-auto"
              onClick={() => {
                if (confirm("Delete this transaction?")) del.mutate(s.id, { onSuccess: () => (toast.ok("Deleted"), onClose()), onError: toast.error });
              }}
            >
              Delete
            </Button>
          </div>
        </div>
      )}
    </Sheet>
  );
}
