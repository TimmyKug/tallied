import { useQuery } from "@tanstack/react-query";
import { Check, Clock, Lock, Sparkles, Split as SplitIcon, Trash2, Unlock, Wand2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { get, post } from "@/lib/api";
import { convertedText, counterparty, cx, date, money, signedAmount, toNum, transferSide } from "@/lib/format";
import { categoryIndex, useCategories, useDeleteSplit, useLedgerRefresh, useMeta, useUpdateSplit } from "@/lib/queries";
import { importedBy, originLabel } from "@/lib/origins";
import { partText } from "@/lib/splits";
import type { Group } from "@/lib/types";
import { Documents } from "./Documents";
import { OriginalData } from "./OriginalData";
import { useToast } from "./toast";
import { CategoryPicker, TagEditor } from "./TxFields";
import { LinkedBooking, PartList, Refunds, SplitEditor } from "./TxSplit";
import { Badge, Button, CategoryDot, Sheet, Spinner, Textarea } from "./ui";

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
  if (source.startsWith("import:")) return importedBy(source);
  return source;
}

/** The real transaction on top; if it is split, its parts, with the chosen one's details.
 *  Opened from one account's list, `account` gives a transfer its direction. */
export function TxSheet({ id: opened, onClose, account }: { id: number | null; onClose: () => void; account?: number }) {
  // Another part of the same transaction chosen in the sheet.
  const [part, setPart] = useState<{ of: number; id: number } | null>(null);
  const id = opened !== null && part?.of === opened ? part.id : opened;
  const [splitting, setSplitting] = useState(false);
  useEffect(() => {
    setPart(null);
    setSplitting(false);
  }, [opened]);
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
          if (!cat || g.splits.length > 1) return;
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

  const isSplit = (group?.splits.length ?? 1) > 1;
  const amount = s ? signedAmount({ ...s, amount: s.group_total }, account) : 0;
  const side = s ? transferSide(s, account) : 0;
  const inAccounts = s?.in_accounts?.filter((a) => account === undefined || a.account_id === account) ?? [];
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
            <div className={cx("font-display num text-5xl", side > 0 ? "text-pos-dim" : side < 0 ? "text-neg-dim" : s.type !== "transfer" && (amount > 0 ? "text-pos" : amount < 0 && "text-neg"))}>
              {money(amount, s.currency, { sign: s.type !== "transfer" || side !== 0 })}
            </div>
            {inAccounts.map((a) => {
              const value = convertedText(s, a.account_id, true);
              return (
                <div key={a.account_id} className="num mt-1 text-sm text-muted">
                  {value ? `${value} in ${a.account}, at that day's exchange rate` : `No exchange rate for ${s.currency}, so the balance of ${a.account} is without it`}
                </div>
              );
            })}
            <div className="mt-2 text-base font-medium">{counterparty(s)}</div>
            <div className="mt-1 flex flex-wrap justify-center gap-1.5">
              <Badge>{s.type}</Badge>
              {s.pending && (
                <Badge tone="warn">
                  <Clock className="size-3" /> pending
                </Badge>
              )}
              {isSplit && <Badge tone="accent">split</Badge>}
              {!isSplit && toNum(s.refunded) > 0 && <Badge tone="pos">{money(s.refunded, s.currency)} refunded</Badge>}
              {s.foreign_amount && !isSplit && <Badge>{money(s.foreign_amount, s.foreign_currency ?? "EUR")}</Badge>}
            </div>
          </div>

          {splitting ? (
            <SplitEditor
              group={group}
              onDone={(g) => {
                setSplitting(false);
                if (g && !g.splits.some((x) => x.id === id)) setPart({ of: opened!, id: g.splits[0]!.id });
              }}
            />
          ) : isSplit ? (
            <PartList group={group} current={s.id} onPick={(p) => setPart({ of: opened!, id: p })} onEdit={() => setSplitting(true)} />
          ) : null}

          {isSplit && !splitting && (
            <div className="flex items-baseline justify-between border-b border-line pb-2">
              <span className="font-medium">{partText(s) || s.category?.name || "This part"}</span>
              <span className={cx("num font-semibold", signedAmount(s) < 0 ? "text-neg" : "text-pos")}>{money(signedAmount(s), s.currency, { sign: true })}</span>
            </div>
          )}

          {s.type !== "transfer" && !s.refund_of && !splitting && (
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
                      else if (c.id) saveCategory({ category_id: c.id }, isSplit ? "Category saved" : "Category saved; future payments will follow");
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

          {!splitting && <Refunds key={s.id} s={s} />}

          {!splitting && <LinkedBooking key={`link-${s.id}`} s={s} onOpen={(other) => setPart({ of: opened!, id: other })} />}

          <div className={splitting ? "hidden" : undefined}>
            <span className="mb-1.5 block text-[13px] font-medium text-muted">Tags</span>
            <TagEditor tags={s.tags.map((t) => t.name)} onChange={(tags) => save({ tags })} />
          </div>

          <div className={splitting ? "hidden" : undefined}>
            <span className="mb-1.5 block text-[13px] font-medium text-muted">Notes</span>
            <Textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              onBlur={() => notes !== s.notes && save({ notes }, "Note saved")}
              rows={2}
              placeholder="Anything to remember…"
              className="resize-none"
            />
          </div>

          <div className="divide-y divide-line rounded-2xl border border-line px-4">
            <Row label="Description">{(group.title ?? s.description) || "–"}</Row>
            <Row label="From">{s.source.name}</Row>
            <Row label="To">{s.destination.name}</Row>
            {s.counterparty_iban && <Row label="IBAN"><span className="font-mono text-xs">{s.counterparty_iban}</span></Row>}
            {s.value_date && s.value_date !== s.date && <Row label="Value date">{date(s.value_date, "long")}</Row>}
            {s.mandate_id && <Row label="Mandate"><span className="font-mono text-xs">{s.mandate_id}</span></Row>}
            {s.creditor_id && <Row label="Creditor ID"><span className="font-mono text-xs">{s.creditor_id}</span></Row>}
            {s.end_to_end_id && <Row label="Reference"><span className="font-mono text-xs">{s.end_to_end_id}</span></Row>}
            {typeof s.extra?.booking_text === "string" && <Row label="Bank text">{s.extra.booking_text}</Row>}
            {s.origins.map((o, i) => {
              const { title, detail } = originLabel(o);
              return (
                <Row key={i} label={o.kind === "file" ? "Imported from" : "Synced from"}>
                  {title}
                  <span className="block text-xs text-muted">{[detail, o.at && date(o.at)].filter(Boolean).join(" · ")}</span>
                </Row>
              );
            })}
            {!s.origins.length && <Row label="Added by">{by(group.created_by) ?? group.created_by}</Row>}
          </div>

          {s.origins.length > 0 && <OriginalData key={`raw-${s.id}`} txId={s.id} />}

          {meta?.paperless_enabled && <Documents txId={s.id} />}

          <div className="flex flex-wrap gap-2">
            <Button
              icon={s.reviewed ? Check : undefined}
              variant={s.reviewed ? "secondary" : "primary"}
              onClick={() => save({ reviewed: !s.reviewed })}
            >
              {s.reviewed ? "Reviewed" : "Mark reviewed"}
            </Button>
            {!isSplit && !splitting && !s.pending && (s.type === "withdrawal" || s.type === "deposit") && (
              <Button icon={SplitIcon} onClick={() => setSplitting(true)}>
                Split
              </Button>
            )}
            <Button icon={Wand2} onClick={() => navigate(`/rules?from=${s.id}`)}>
              Make a rule
            </Button>
            <Button
              icon={Trash2}
              variant="danger"
              className="ml-auto"
              onClick={() => {
                if (confirm(isSplit ? "Delete the whole transaction with all its parts?" : s.linked ? `Delete this transaction? The one in ${s.linked.account} stays.` : "Delete this transaction?")) del.mutate(s.id, { onSuccess: () => (toast.ok("Deleted"), onClose()), onError: toast.error });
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
