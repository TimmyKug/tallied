import { useQuery } from "@tanstack/react-query";
import * as Clipboard from "expo-clipboard";
import { router, Stack, useLocalSearchParams } from "expo-router";
import * as WebBrowser from "expo-web-browser";
import { Check, ChevronRight, Clock, ExternalLink, FileText, Lock, Pencil, Sparkles, Split as SplitIcon, Trash2, Unlock, Wand2, X } from "lucide-react-native";
import { useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import { CategoryPicker } from "@/components/CategoryPicker";
import { OriginalData } from "@/components/OriginalData";
import { TagEditor } from "@/components/TagEditor";
import { useToast } from "@/components/toast";
import { LinkedBooking, PartList, Refunds, SplitEditor } from "@/components/TxSplit";
import {
  Badge,
  Button,
  Card,
  CategoryDot,
  DateField,
  Divider,
  ErrorNote,
  ErrorState,
  Field,
  IconButton,
  Input,
  SearchInput,
  Sheet,
  SheetBody,
  Skeleton,
  T,
} from "@/components/ui";
import { get, post } from "@/lib/api";
import { confirm } from "@/lib/confirm";
import { convertedText, amountInput, counterparty, date, isOwn, money, parseAmount, signedAmount, toNum, transferSide } from "@/lib/format";
import { categoryIndex, useCategories, useDeleteSplit, useLedgerRefresh, useMeta, useUpdateSplit } from "@/lib/queries";
import { importedBy, originLabel } from "@/lib/origins";
import { partText } from "@/lib/splits";
import { useTheme } from "@/lib/theme";
import type { Group, Split } from "@/lib/types";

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

function Detail({ label, value, mono, note }: { label: string; value: string; mono?: boolean; note?: string }) {
  const toast = useToast();
  return (
    <Pressable
      onLongPress={() => {
        Clipboard.setStringAsync(value).then(() => toast(`${label} copied`));
      }}
      style={{ flexDirection: "row", gap: 16, paddingVertical: 11, paddingHorizontal: 16 }}
    >
      <T v="small" tone="muted">
        {label}
      </T>
      <T v="small" selectable style={[{ flex: 1, textAlign: "right" }, mono && { fontFamily: "monospace", fontSize: 12 }]}>
        {value}
        {note ? (
          <T v="caption" tone="muted">
            {`\n${note}`}
          </T>
        ) : null}
      </T>
    </Pressable>
  );
}

export default function TransactionScreen() {
  const { c } = useTheme();
  // Opened from one account's list, `account` gives a transfer its direction.
  const params = useLocalSearchParams<{ id: string; account?: string }>();
  const id = Number(params.id);
  const account = params.account ? Number(params.account) : undefined;
  const q = useQuery({ queryKey: ["transaction", id], queryFn: () => get<Group>(`/transactions/${id}`) });
  const group = q.data;
  const s = group?.splits.find((x) => x.id === id);
  const update = useUpdateSplit();
  const del = useDeleteSplit();
  const toast = useToast();
  const refresh = useLedgerRefresh();
  const meta = useMeta().data;
  const { data: cats } = useCategories();
  const [picking, setPicking] = useState(false);
  const [editing, setEditing] = useState(false);
  const [splitting, setSplitting] = useState(false);
  const [notes, setNotes] = useState<string | null>(null);
  const [offer, setOffer] = useState<{ ids: number[]; payee: string; categoryId: number; category: string } | null>(null);
  const [filing, setFiling] = useState(false);

  const fail = (e: unknown) => toast((e as Error).message, { tone: "neg" });
  const save = (body: Record<string, unknown>, msg?: string) => update.mutate({ id, ...body }, { onSuccess: () => msg && toast(msg), onError: fail });

  const saveCategory = (body: Record<string, unknown>, msg: string) =>
    update.mutate(
      { id, ...body },
      {
        onSuccess: async (g) => {
          toast(msg);
          const cat = g.splits.find((x) => x.id === id)?.category;
          if (!cat || g.splits.length > 1) return;
          const sim = await get<{ payee: string | null; ids: number[] }>(`/transactions/${id}/similar`).catch(() => null);
          if (sim?.payee && sim.ids.length) setOffer({ ids: sim.ids, payee: sim.payee, categoryId: cat.id, category: cat.name });
        },
        onError: fail,
      },
    );

  const fileSimilar = async () => {
    if (!offer) return;
    setFiling(true);
    try {
      await post("/transactions/bulk", { ids: offer.ids, category_id: offer.categoryId });
      toast(`Filed ${offer.ids.length} more under ${offer.category}`);
      setOffer(null);
      refresh();
    } catch (e) {
      fail(e);
    } finally {
      setFiling(false);
    }
  };

  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!s || !group) {
    return (
      <View style={{ padding: 20, gap: 16, alignItems: "center" }}>
        <Skeleton height={56} width={220} />
        <Skeleton height={20} width={160} />
        <Skeleton height={60} width="100%" radius={16} />
        <Skeleton height={60} width="100%" radius={16} />
        <Skeleton height={200} width="100%" radius={20} />
      </View>
    );
  }

  // The real transaction on top; if it is split, its parts, with the chosen one's details.
  const isSplit = group.splits.length > 1;
  const amount = signedAmount({ ...s, amount: s.group_total }, account);
  const side = transferSide(s, account);
  const transfer = s.type === "transfer";
  const inAccounts = s.in_accounts?.filter((a) => account === undefined || a.account_id === account) ?? [];
  const prov = s.provenance?.category_id;
  const idx = categoryIndex(cats);
  const catTop = s.category ? idx.top(idx.byId.get(s.category.id)) : undefined;
  const suggestedId = s.extra?.suggested_category_id as number | undefined;
  const suggestion = suggestedId ? idx.byId.get(suggestedId) : undefined;

  return (
    <>
      <Stack.Screen options={{ title: date(s.date, "day"), headerRight: () => <IconButton icon={Pencil} label="Edit details" onPress={() => setEditing(true)} /> }} />
      <ScrollView style={{ flex: 1, backgroundColor: c.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <View style={{ alignItems: "center", paddingVertical: 12 }}>
          <T v="hero" num tone={side > 0 ? "posDim" : side < 0 ? "negDim" : transfer || !amount ? "text" : amount > 0 ? "pos" : "neg"} adjustsFontSizeToFit numberOfLines={1}>
            {money(amount, s.currency, { sign: !transfer || side !== 0 })}
          </T>
          {inAccounts.map((a) => {
            const value = convertedText(s, a.account_id, true);
            return (
              <T key={a.account_id} num center tone="muted" style={{ marginTop: 4 }}>
                {value ? `${value} in ${a.account}, at that day's exchange rate` : `No exchange rate for ${s.currency}, so the balance of ${a.account} is without it`}
              </T>
            );
          })}
          <T v="title" center style={{ marginTop: 8 }}>
            {counterparty(s)}
          </T>
          <View style={{ flexDirection: "row", flexWrap: "wrap", justifyContent: "center", gap: 6, marginTop: 8 }}>
            <Badge>{s.type}</Badge>
            {s.pending && (
              <Badge tone="warn">
                <Clock size={10} color={c.warn} /> pending
              </Badge>
            )}
            {isSplit && <Badge tone="accent">split</Badge>}
            {!isSplit && toNum(s.refunded) > 0 && <Badge tone="pos">{money(s.refunded, s.currency)} refunded</Badge>}
            {s.foreign_amount && !isSplit && <Badge>{money(s.foreign_amount, s.foreign_currency ?? "EUR")}</Badge>}
            {s.reviewed && <Badge tone="accent">reviewed</Badge>}
          </View>
        </View>

        {isSplit && (
          <>
            <PartList group={group} current={s.id} onPick={(p) => p !== s.id && router.replace(`/tx/${p}`)} onEdit={() => setSplitting(true)} />
            <View style={{ flexDirection: "row", alignItems: "baseline", marginTop: 20, gap: 12 }}>
              <T v="title" style={{ flex: 1 }} numberOfLines={1}>
                {partText(s) || s.category?.name || "This part"}
              </T>
              <T v="title" num tone={signedAmount(s) < 0 ? "neg" : "pos"}>
                {money(signedAmount(s), s.currency, { sign: true })}
              </T>
            </View>
          </>
        )}

        {!transfer && !s.refund_of && (
          <View style={{ marginTop: 14 }}>
            <View style={{ flexDirection: "row", alignItems: "center", marginBottom: 6 }}>
              <T v="label" tone="muted" style={{ flex: 1 }}>
                Category
              </T>
              {prov && (
                <View style={{ flexDirection: "row", alignItems: "center", gap: 4 }}>
                  {prov.locked && <Lock size={11} color={c.faint} />}
                  <T v="caption" tone="faint">
                    set by {by(prov.by)}
                  </T>
                  {prov.locked && (
                    <Pressable hitSlop={8} onPress={() => save({ unlock: ["category_id"] }, "Automation may change it again")} style={{ flexDirection: "row", alignItems: "center", gap: 3, marginLeft: 6 }}>
                      <Unlock size={11} color={c.accent} />
                      <T v="caption" tone="accent">
                        unlock
                      </T>
                    </Pressable>
                  )}
                </View>
              )}
            </View>
            <Card onPress={() => setPicking(true)} style={{ flexDirection: "row", alignItems: "center", gap: 12, padding: 12 }}>
              {s.category ? (
                <>
                  <CategoryDot icon={s.category.icon ?? catTop?.icon} color={s.category.color ?? catTop?.color} />
                  <T weight="medium" style={{ flex: 1 }}>
                    {s.category.name}
                  </T>
                </>
              ) : (
                <T tone="warn" style={{ flex: 1, paddingVertical: 8, paddingLeft: 4 }}>
                  Choose a category…
                </T>
              )}
              <ChevronRight size={18} color={c.faint} />
            </Card>
            {!s.category && suggestion && (
              <Pressable onPress={() => saveCategory({ category_id: suggestion.id }, "Category saved")} style={{ flexDirection: "row", alignItems: "center", gap: 6, marginTop: 10 }}>
                <Sparkles size={15} color={c.accent} />
                <T v="small" tone="accent">
                  Suggestion: {suggestion.name}
                </T>
              </Pressable>
            )}
            {offer && (
              <View style={{ marginTop: 10, borderRadius: 16, backgroundColor: c.accentSoft, padding: 14, gap: 10 }}>
                <View style={{ flexDirection: "row", gap: 10 }}>
                  <Wand2 size={16} color={c.accent} />
                  <T v="small" style={{ flex: 1 }}>
                    {offer.ids.length} more from <T v="small" weight="semibold">{offer.payee}</T> {offer.ids.length === 1 ? "has" : "have"} no category.
                  </T>
                  <Pressable hitSlop={10} onPress={() => setOffer(null)} accessibilityLabel="Dismiss">
                    <X size={16} color={c.faint} />
                  </Pressable>
                </View>
                <Button title={`File under ${offer.category}`} size="sm" onPress={fileSimilar} loading={filing} />
              </View>
            )}
          </View>
        )}

        <Refunds key={s.id} s={s} />

        <LinkedBooking key={`link-${s.id}`} s={s} onOpen={(other) => router.push(`/tx/${other}`)} />

        <Field label="Tags" style={{ marginTop: 18 }}>
          <TagEditor tags={s.tags.map((t) => t.name)} onChange={(tags) => save({ tags })} />
        </Field>

        <Field label="Notes">
          <Input
            multiline
            value={notes ?? s.notes}
            onChangeText={setNotes}
            onBlur={() => notes !== null && notes !== s.notes && save({ notes }, "Note saved")}
            placeholder="Anything to remember…"
          />
        </Field>

        <Card style={{ marginTop: 4 }}>
          <Detail label="Description" value={(group.title ?? s.description) || "–"} />
          <Divider inset={16} />
          <Detail label="From" value={s.source.name} />
          <Divider inset={16} />
          <Detail label="To" value={s.destination.name} />
          {s.counterparty_iban && (
            <>
              <Divider inset={16} />
              <Detail label="IBAN" value={s.counterparty_iban} mono />
            </>
          )}
          {s.value_date && s.value_date !== s.date && (
            <>
              <Divider inset={16} />
              <Detail label="Value date" value={date(s.value_date, "long")} />
            </>
          )}
          {s.mandate_id && (
            <>
              <Divider inset={16} />
              <Detail label="Mandate" value={s.mandate_id} mono />
            </>
          )}
          {s.creditor_id && (
            <>
              <Divider inset={16} />
              <Detail label="Creditor ID" value={s.creditor_id} mono />
            </>
          )}
          {s.end_to_end_id && (
            <>
              <Divider inset={16} />
              <Detail label="Reference" value={s.end_to_end_id} mono />
            </>
          )}
          {typeof s.extra?.booking_text === "string" && (
            <>
              <Divider inset={16} />
              <Detail label="Bank text" value={s.extra.booking_text} />
            </>
          )}
          {s.origins?.map((o, i) => {
            const { title, detail } = originLabel(o);
            return (
              <View key={i}>
                <Divider inset={16} />
                <Detail label={o.kind === "file" ? "Imported from" : "Synced from"} value={title} note={[detail, o.at && date(o.at)].filter(Boolean).join(" · ")} />
              </View>
            );
          })}
          {!s.origins?.length && (
            <>
              <Divider inset={16} />
              <Detail label="Added by" value={by(group.created_by) ?? group.created_by} />
            </>
          )}
        </Card>

        {!!s.origins?.length && <OriginalData key={`raw-${s.id}`} txId={s.id} />}

        {meta?.paperless_enabled && <Documents txId={s.id} />}

        <View style={{ flexDirection: "row", gap: 10, marginTop: 22 }}>
          <Button title={s.reviewed ? "Reviewed" : "Mark reviewed"} icon={s.reviewed ? Check : undefined} variant={s.reviewed ? "secondary" : "primary"} flex onPress={() => save({ reviewed: !s.reviewed })} />
          <Button title="Make a rule" icon={Wand2} flex onPress={() => router.push({ pathname: "/rules/edit", params: { from: String(s.id) } })} />
        </View>
        {!isSplit && !s.pending && (s.type === "withdrawal" || s.type === "deposit") && (
          <Button title="Split into parts" icon={SplitIcon} style={{ marginTop: 10 }} onPress={() => setSplitting(true)} />
        )}
        <Button
          title="Delete transaction"
          icon={Trash2}
          variant="danger"
          style={{ marginTop: 10 }}
          onPress={async () => {
            if (await confirm(isSplit ? "Delete the whole transaction with all its parts?" : s.linked ? `Delete this transaction? The one in ${s.linked.account} stays.` : "Delete this transaction?", "This can't be undone.")) {
              del.mutate(s.id, {
                onSuccess: () => {
                  toast("Deleted");
                  router.back();
                },
                onError: fail,
              });
            }
          }}
        />
      </ScrollView>

      <CategoryPicker
        open={picking}
        onClose={() => setPicking(false)}
        value={s.category_id}
        onPick={(p) => {
          if (p === null) save({ clear_category: true }, "Category removed");
          else if (p.id) saveCategory({ category_id: p.id }, isSplit ? "Category saved" : "Category saved; future payments will follow");
          else saveCategory({ category_name: p.name }, "Category created");
        }}
      />
      {splitting && (
        <SplitEditor
          group={group}
          onClose={(g) => {
            setSplitting(false);
            if (g && !g.splits.some((x) => x.id === s.id)) router.replace(`/tx/${g.splits[0]!.id}`);
          }}
        />
      )}
      <EditDetails s={s} open={editing} onClose={() => setEditing(false)} />
    </>
  );
}

/** Edit date, amount, description and payee. */
function EditDetails({ s, open, onClose }: { s: Split; open: boolean; onClose: () => void }) {
  const update = useUpdateSplit();
  const toast = useToast();
  const fromOwn = isOwn(s.source.type);
  const payeeKey = s.type === "transfer" ? null : fromOwn ? "destination_name" : "source_name";
  const [f, setF] = useState({ date: s.date, amount: amountInput(s.amount), description: s.description, payee: fromOwn ? s.destination.name : s.source.name, pending: s.pending });
  const submit = () => {
    const body: Record<string, unknown> = { id: s.id };
    if (f.date !== s.date) body.date = f.date;
    const amt = parseAmount(f.amount);
    if (Number(amt) !== Number(s.amount)) body.amount = amt;
    if (f.description !== s.description) body.description = f.description;
    if (payeeKey && f.payee.trim() && f.payee.trim() !== (fromOwn ? s.destination.name : s.source.name)) body[payeeKey] = f.payee.trim();
    if (Object.keys(body).length === 1) return onClose();
    update.mutate(body as { id: number }, {
      onSuccess: () => {
        toast("Saved");
        onClose();
      },
    });
  };
  return (
    <Sheet open={open} onClose={onClose} title="Edit transaction">
      <SheetBody>
        <View style={{ flexDirection: "row", gap: 12 }}>
          {/* A part's amount changes with the split, so the parts always add up. */}
          {s.group_parts === 1 && (
            <Field label="Amount" style={{ flex: 1 }}>
              <Input value={f.amount} onChangeText={(amount) => setF({ ...f, amount })} keyboardType="decimal-pad" />
            </Field>
          )}
          <Field label="Date" style={{ flex: 1.3 }}>
            <DateField value={f.date} onChange={(d) => d && setF({ ...f, date: d })} />
          </Field>
        </View>
        {payeeKey && (
          <Field label={fromOwn ? "Payee" : "Payer"} hint="Renaming moves this transaction to that payee (created if new).">
            <Input value={f.payee} onChangeText={(payee) => setF({ ...f, payee })} />
          </Field>
        )}
        <Field label="Description">
          <Input value={f.description} onChangeText={(description) => setF({ ...f, description })} />
        </Field>
        <ErrorNote error={update.error} />
        <Button title="Save" variant="primary" size="lg" loading={update.isPending} onPress={submit} />
      </SheetBody>
    </Sheet>
  );
}

type Docs = { query: string; documents: { id: number; title: string; created: string | null; url: string }[] };

/** Paperless documents that probably belong to the transaction. */
function Documents({ txId }: { txId: number }) {
  const { c } = useTheme();
  const [q, setQ] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const { data, error, isFetching } = useQuery({
    queryKey: ["documents", txId, q],
    queryFn: () => get<Docs>(`/transactions/${txId}/documents`, q ? { q } : undefined),
    staleTime: 60_000,
    retry: false,
  });
  return (
    <View style={{ marginTop: 18 }}>
      <T v="label" tone="muted" style={{ marginBottom: 6 }}>
        Documents {isFetching ? "…" : ""}
      </T>
      <SearchInput value={draft} onChangeText={setDraft} placeholder={data?.query ? `Searching for “${data.query}”` : "Search Paperless"} />
      <Button title="Search" size="sm" variant="ghost" onPress={() => setQ(draft.trim() || null)} style={{ alignSelf: "flex-end" }} />
      {error ? (
        <T v="small" tone="muted">
          {error instanceof Error ? error.message : "Paperless is not reachable."}
        </T>
      ) : data && !data.documents.length ? (
        <T v="small" tone="muted">
          Nothing in Paperless around this date{data.query ? ` for “${data.query}”` : ""}.
        </T>
      ) : (
        <Card>
          {data?.documents.map((d, i) => (
            <View key={d.id}>
              {i > 0 && <Divider inset={16} />}
              <Pressable onPress={() => WebBrowser.openBrowserAsync(d.url)} style={{ flexDirection: "row", alignItems: "center", gap: 10, padding: 14 }}>
                <FileText size={16} color={c.accent} />
                <T v="small" style={{ flex: 1 }} numberOfLines={1}>
                  {d.title}
                </T>
                <T v="caption" tone="faint">
                  {date(d.created)}
                </T>
                <ExternalLink size={14} color={c.faint} />
              </Pressable>
            </View>
          ))}
        </Card>
      )}
    </View>
  );
}
