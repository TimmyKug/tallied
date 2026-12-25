import { useQuery } from "@tanstack/react-query";
import { ArrowLeftRight, Plus, Split as SplitIcon, Undo2, Unlink, X } from "lucide-react-native";
import { useState } from "react";
import { ActivityIndicator, Pressable, View } from "react-native";
import { get } from "@/lib/api";
import { amountInput, counterparty, date, money, parseAmount, signedAmount, toNum } from "@/lib/format";
import { categoryIndex, useCategories, useLink, useSplit, useUpdateSplit } from "@/lib/queries";
import { complete, counterpart, left, linkable, ownAccount, partText } from "@/lib/splits";
import { useTheme } from "@/lib/theme";
import type { Group, Split } from "@/lib/types";
import { type CategoryPick, CategoryPicker } from "./CategoryPicker";
import { TagEditor } from "./TagEditor";
import { useToast } from "./toast";
import { Button, Card, CategoryDot, Divider, ErrorNote, Field, FieldButton, IconButton, Input, SearchInput, Sheet, SheetBody, T } from "./ui";

type Draft = { key: number; id?: number; amount: string; text: string; category: CategoryPick; tags: string[] };

/** Divide a transaction into parts. Its own amount stays as booked. Mount it fresh to open it. */
export function SplitEditor({ group, onClose }: { group: Group; onClose: (g?: Group) => void }) {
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
    const other = counterpart(
      total,
      parts.map((p, j) => parseAmount(j === i ? amount : p.amount)),
      i,
    );
    setParts((ps) => ps.map((p, j) => (j === i ? { ...p, amount } : other !== null ? { ...p, amount: amountInput(other) } : p)));
  };
  const save = (body: Record<string, unknown>[], msg: string) =>
    split.mutate(
      { id: first.id, parts: body },
      {
        onSuccess: (g) => {
          toast(msg);
          onClose(g);
        },
      },
    );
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
  const picked = parts.findIndex((p) => p.key === picking);

  return (
    <>
      <Sheet open onClose={() => onClose()} title={`Split ${money(total, first.currency)}`} fill>
        <SheetBody>
          {parts.map((p, i) => {
            const cat = p.category?.id ? idx.byId.get(p.category.id) : undefined;
            const top = idx.top(cat);
            return (
              <View key={p.key} style={{ marginBottom: 12 }}>
                <View style={{ flexDirection: "row", alignItems: "center", marginBottom: 4 }}>
                  <T v="titleSmall" tone="muted" style={{ flex: 1 }}>
                    Part {i + 1}
                  </T>
                  {parts.length > 2 && <IconButton icon={X} label={`Remove part ${i + 1}`} onPress={() => setParts(parts.filter((_, j) => j !== i))} />}
                </View>
                <View style={{ flexDirection: "row", gap: 12 }}>
                  <Field label="Amount" style={{ flex: 1 }}>
                    <Input value={p.amount} onChangeText={(v) => setAmount(i, v)} keyboardType="decimal-pad" />
                  </Field>
                  <Field label="What for?" style={{ flex: 1.6 }}>
                    <Input value={p.text} onChangeText={(text) => set(i, { text })} />
                  </Field>
                </View>
                <Field label="Category">
                  <FieldButton onPress={() => setPicking(p.key)}>
                    {cat ? <CategoryDot size="sm" icon={cat.icon ?? top?.icon} color={cat.color ?? top?.color} /> : null}
                    <T tone={cat || p.category?.name ? "text" : "muted"} numberOfLines={1} style={{ flex: 1 }}>
                      {cat ? idx.fullName(cat) : (p.category?.name ?? "Choose…")}
                    </T>
                  </FieldButton>
                </Field>
                <TagEditor tags={p.tags} onChange={(tags) => set(i, { tags })} />
              </View>
            );
          })}
          <T v="small" center tone={rest === 0 ? "pos" : "warn"} style={{ marginVertical: 8 }}>
            {rest === 0 ? "The parts add up" : rest > 0 ? `${money(rest, first.currency)} left` : `${money(-rest, first.currency)} too much`}
          </T>
          <Button
            title="Add part"
            icon={Plus}
            onPress={() => {
              setParts([...parts, { key: next, amount: rest > 0 ? amountInput(rest) : "", text: "", category: null, tags: [] }]);
              setNext(next + 1);
            }}
          />
          {group.splits.length > 1 && (
            <Button title="Undo split" icon={Undo2} variant="ghost" style={{ marginTop: 8 }} onPress={() => save([{ id: first.id, amount: total }], "Split removed")} />
          )}
          <ErrorNote error={split.error} />
          <Button title="Save split" variant="primary" size="lg" style={{ marginTop: 8 }} loading={split.isPending} disabled={!complete(total, amounts)} onPress={submit} />
        </SheetBody>
      </Sheet>
      <CategoryPicker open={picking !== null} onClose={() => setPicking(null)} value={parts[picked]?.category?.id ?? null} onPick={(c) => picked >= 0 && set(picked, { category: c })} />
    </>
  );
}

/** The parts of a split transaction; the chosen one is shown below. */
export function PartList({ group, current, onPick, onEdit }: { group: Group; current: number; onPick: (id: number) => void; onEdit: () => void }) {
  const { c } = useTheme();
  const { data: cats } = useCategories();
  const idx = categoryIndex(cats);
  return (
    <View style={{ marginTop: 14 }}>
      <View style={{ flexDirection: "row", alignItems: "center", marginBottom: 6 }}>
        <T v="label" tone="muted" style={{ flex: 1 }}>
          Split into {group.splits.length} parts
        </T>
        <Pressable accessibilityRole="button" hitSlop={10} onPress={onEdit} style={{ flexDirection: "row", alignItems: "center", gap: 4 }}>
          <SplitIcon size={13} color={c.accent} />
          <T v="caption" tone="accent">
            Change split
          </T>
        </Pressable>
      </View>
      <Card style={{ overflow: "hidden" }}>
        {group.splits.map((p, i) => {
          const top = p.category ? idx.top(idx.byId.get(p.category.id)) : undefined;
          return (
            <View key={p.id}>
              {i > 0 && <Divider />}
              <Pressable
                accessibilityRole="button"
                accessibilityState={{ selected: p.id === current }}
                onPress={() => onPick(p.id)}
                style={{ flexDirection: "row", alignItems: "center", gap: 10, padding: 12, backgroundColor: p.id === current ? c.accentSoft : undefined }}
              >
                {p.category ? <CategoryDot size="sm" icon={p.category.icon ?? top?.icon} color={p.category.color ?? top?.color} /> : null}
                <View style={{ flex: 1 }}>
                  <T v="small" numberOfLines={1} tone={partText(p) || p.category ? "text" : "warn"}>
                    {partText(p) || p.category?.name || "Uncategorised"}
                  </T>
                  {toNum(p.refunded) > 0 && (
                    <T v="caption" tone="muted">
                      {money(p.refunded, p.currency)} refunded
                    </T>
                  )}
                </View>
                <T v="small" num weight="medium">
                  {money(p.amount, p.currency)}
                </T>
              </Pressable>
            </View>
          );
        })}
      </Card>
    </View>
  );
}

/** Link money that came back to the expense it was for, from either side. */
export function Refunds({ s }: { s: Split }) {
  const { c } = useTheme();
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
    update.mutate(
      { id: refund, refund_of_id: of },
      {
        onSuccess: () => {
          toast(msg);
          setAdding(false);
        },
        onError: (e) => toast((e as Error).message, { tone: "neg" }),
      },
    );
  const linked = expense ? s.refunds : s.refund_of ? [s.refund_of] : [];
  const canAdd = expense ? open > 0 : !s.refund_of;
  return (
    <View style={{ marginTop: 18 }}>
      <T v="label" tone="muted" style={{ marginBottom: 6 }}>
        {expense ? "Refunds" : "Refund for"}
      </T>
      {linked.length > 0 && (
        <Card style={{ marginBottom: 8 }}>
          {linked.map((r, i) => (
            <View key={r.id}>
              {i > 0 && <Divider inset={16} />}
              <View style={{ flexDirection: "row", alignItems: "center", gap: 10, paddingLeft: 16, paddingRight: 4 }}>
                <T v="small" style={{ flex: 1 }} numberOfLines={1}>
                  {r.payee} · {date(r.date)}
                </T>
                <T v="small" num weight="medium">
                  {money(r.amount, r.currency)}
                </T>
                <IconButton icon={X} label="Remove refund" onPress={() => link(expense ? r.id : s.id, null, "Refund removed")} />
              </View>
            </View>
          ))}
          {expense && (
            <>
              <Divider inset={16} />
              <View style={{ flexDirection: "row", paddingHorizontal: 16, paddingVertical: 11 }}>
                <T v="small" tone="muted" style={{ flex: 1 }}>
                  Counts as spent
                </T>
                <T v="small" num weight="medium">
                  {money(open, s.currency)}
                </T>
              </View>
            </>
          )}
        </Card>
      )}
      {!expense && s.refund_of && (
        <T v="caption" tone="faint">
          Lowers that expense instead of counting as income.
        </T>
      )}
      {canAdd && <Button title={expense ? "Add a refund" : "This is a refund"} icon={Undo2} onPress={() => setAdding(true)} />}
      <Sheet open={adding} onClose={() => setAdding(false)} title={expense ? "Who paid you back?" : "What was it for?"} fill>
        <View style={{ paddingHorizontal: 16, paddingBottom: 8 }}>
          <SearchInput value={draft} onChangeText={setDraft} placeholder="Search" onSubmitEditing={() => setQ(draft.trim())} />
        </View>
        <SheetBody>
          <ErrorNote error={candidates.error} />
          {candidates.isPending && <ActivityIndicator color={c.accent} style={{ marginVertical: 20 }} />}
          {candidates.data?.map((x) => (
            <Pressable
              key={x.id}
              accessibilityRole="button"
              onPress={() => link(expense ? x.id : s.id, expense ? s.id : x.id, "Refund linked")}
              style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 10 }}
            >
              <View style={{ flex: 1 }}>
                <T numberOfLines={1}>{counterparty(x)}</T>
                <T v="small" tone="muted" numberOfLines={1}>
                  {[date(x.date), x.category?.name, x.group_parts > 1 ? partText(x) || "part of a split" : x.description].filter(Boolean).join(" · ")}
                </T>
              </View>
              <T num weight="medium">
                {money(x.amount, x.currency)}
              </T>
            </Pressable>
          ))}
          {candidates.data && !candidates.data.length && <T tone="muted">Nothing fits.</T>}
          <T v="caption" tone="faint" style={{ marginTop: 12 }}>
            {expense
              ? `Payments up to ${money(open, s.currency)}. If you got more than that, split the incoming payment first.`
              : `Expenses with at least ${money(s.amount, s.currency)} left. If this payment covers several, split it first.`}
          </T>
        </SheetBody>
      </Sheet>
    </View>
  );
}

/** The two sides of a transfer, each a booking of its own account: open the other one, undo
 *  the link, or choose the other one by hand. */
export function LinkedBooking({ s, onOpen }: { s: Split; onOpen: (id: number) => void }) {
  const { c } = useTheme();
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
    link.mutate(
      { id: s.id, other: id },
      {
        onSuccess: () => {
          toast(msg);
          setAdding(false);
        },
        onError: (e) => toast((e as Error).message, { tone: "neg" }),
      },
    );
  return (
    <View style={{ marginTop: 18 }}>
      <T v="label" tone="muted" style={{ marginBottom: 6 }}>
        {s.type === "transfer" ? "Other side of this transfer" : "Transfer"}
      </T>
      {other ? (
        <>
          <Card onPress={() => onOpen(other.id)} style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingLeft: 16, paddingRight: 4, paddingVertical: 8 }}>
            <View style={{ flex: 1 }}>
              <T weight="medium" numberOfLines={1}>
                {other.account}
              </T>
              <T v="small" tone="muted" numberOfLines={1}>
                {[date(other.date), other.description].filter(Boolean).join(" · ")}
              </T>
            </View>
            <T num weight="medium" tone={s.side === "source" ? "posDim" : "negDim"}>
              {money(s.side === "source" ? Number(other.amount) : -Number(other.amount), other.currency, { sign: true })}
            </T>
            <IconButton icon={Unlink} label="Unlink" onPress={() => !link.isPending && save(null, "Unlinked")} />
          </Card>
          <T v="caption" tone="faint" style={{ marginTop: 6 }}>
            Neither counts as income or spending. Unlinked, both do.
          </T>
        </>
      ) : (
        <Button title={s.type === "transfer" ? "Link the other booking" : "Link as a transfer"} icon={ArrowLeftRight} onPress={() => setAdding(true)} />
      )}
      <Sheet open={adding} onClose={() => setAdding(false)} title="The other side of the transfer" fill>
        <View style={{ paddingHorizontal: 16, paddingBottom: 8 }}>
          <SearchInput value={draft} onChangeText={setDraft} placeholder="Search" onSubmitEditing={() => setQ(draft.trim())} />
        </View>
        <SheetBody>
          <ErrorNote error={candidates.error} />
          {candidates.isPending && <ActivityIndicator color={c.accent} style={{ marginVertical: 20 }} />}
          {candidates.data?.map((x) => (
            <Pressable
              key={x.id}
              accessibilityRole="button"
              onPress={() => !link.isPending && save(x.id, "Linked as a transfer")}
              style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 10 }}
            >
              <View style={{ flex: 1 }}>
                <T numberOfLines={1}>{counterparty(x)}</T>
                <T v="small" tone="muted" numberOfLines={1}>
                  {[date(x.date), ownAccount(x), x.description].filter(Boolean).join(" · ")}
                </T>
              </View>
              <T num weight="medium">
                {money(signedAmount(x), x.currency, { sign: x.type !== "transfer" || !!x.side })}
              </T>
            </Pressable>
          ))}
          {candidates.data && !candidates.data.length && <T tone="muted">Nothing fits.</T>}
          <T v="caption" tone="faint" style={{ marginTop: 12 }}>
            Both transactions stay, each in its own account, and no longer count as income or spending.
          </T>
        </SheetBody>
      </Sheet>
    </View>
  );
}
