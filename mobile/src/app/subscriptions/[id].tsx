import { useMutation } from "@tanstack/react-query";
import { router, Stack, useLocalSearchParams } from "expo-router";
import { Check, ChevronRight, FileText, Pencil, X } from "lucide-react-native";
import { useState } from "react";
import { ScrollView, View } from "react-native";
import { CancelLetter } from "@/components/CancelLetter";
import { CategoryPicker } from "@/components/CategoryPicker";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CategoryDot, DateField, ErrorNote, ErrorState, Field, IconButton, Input, Money, Row, Select, Sheet, SheetBody, Skeleton, T } from "@/components/ui";
import { patch } from "@/lib/api";
import { amountInput, date, money, parseAmount } from "@/lib/format";
import { categoryIndex, useCategories, useLedgerRefresh, useSubscriptions } from "@/lib/queries";
import { INTERVAL, INTERVAL_OPTIONS } from "@/lib/subscriptions";
import { useTheme } from "@/lib/theme";
import type { Subscription } from "@/lib/types";

const STATUS: Record<string, [string, "accent" | "neutral" | "warn" | "neg"]> = {
  active: ["active", "accent"],
  detected: ["unconfirmed", "warn"],
  cancelled: ["cancelled", "neutral"],
  dismissed: ["not a subscription", "neutral"],
};

export default function SubscriptionScreen() {
  const { c } = useTheme();
  const id = Number(useLocalSearchParams<{ id: string }>().id);
  const q = useSubscriptions();
  const sub = q.data?.find((s) => s.id === id);
  const { data: cats } = useCategories();
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const [letter, setLetter] = useState(false);
  const [editing, setEditing] = useState(false);
  const [picking, setPicking] = useState(false);
  const [f, setF] = useState<{ notice: string; end: string | null; notes: string } | null>(null);
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => patch(`/subscriptions/${id}`, body),
    onSuccess: () => {
      refresh();
      toast("Saved");
    },
    onError: (e) => toast((e as Error).message, { tone: "neg" }),
  });

  if (q.error) return <ErrorState error={q.error} onRetry={() => q.refetch()} />;
  if (!sub) {
    return (
      <View style={{ padding: 20, gap: 14, alignItems: "center" }}>
        {q.isPending ? (
          <>
            <Skeleton height={56} width={200} />
            <Skeleton height={120} width="100%" radius={20} />
          </>
        ) : (
          <T tone="muted">This subscription no longer exists.</T>
        )}
      </View>
    );
  }
  const form = f ?? { notice: sub.notice_period_days?.toString() ?? "", end: sub.contract_end, notes: sub.notes };
  const idx = categoryIndex(cats);
  const cat = sub.category_id ? idx.byId.get(sub.category_id) : undefined;
  const top = cat ? idx.top(cat) : undefined;
  const amounts = sub.evidence.last_amounts?.map(Number) ?? [];
  const maxAmount = Math.max(1, ...amounts);
  const [label, tone] = STATUS[sub.status] ?? [sub.status, "neutral"];

  const stat = (title: string, value: string) => (
    <View style={{ flex: 1, backgroundColor: c.surface2, borderRadius: 16, padding: 12 }}>
      <T v="caption" tone="muted">
        {title}
      </T>
      <T v="small" weight="medium" style={{ marginTop: 2 }}>
        {value}
      </T>
    </View>
  );

  return (
    <>
      <Stack.Screen options={{ title: sub.name, headerRight: () => <IconButton icon={Pencil} label="Edit" onPress={() => setEditing(true)} /> }} />
      <ScrollView style={{ flex: 1, backgroundColor: c.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <View style={{ alignItems: "center", paddingVertical: 10 }}>
          <Money value={sub.amount_max} currency={sub.currency} v="hero" />
          <T v="small" tone="muted" style={{ marginTop: 4 }}>
            {INTERVAL[sub.interval] ?? sub.interval}
            {sub.monthly_cost && sub.interval !== "month" ? ` · ${money(sub.monthly_cost, sub.currency)} a month` : ""}
          </T>
          <View style={{ marginTop: 8 }}>
            <Badge tone={tone}>{label}</Badge>
          </View>
        </View>

        {sub.status === "detected" && (
          <View style={{ flexDirection: "row", gap: 10, marginTop: 8 }}>
            <Button title="Not a subscription" icon={X} flex onPress={() => save.mutate({ status: "dismissed" }, { onSuccess: () => router.back() })} />
            <Button title="Confirm" icon={Check} variant="primary" flex onPress={() => save.mutate({ status: "active" })} />
          </View>
        )}

        <View style={{ gap: 10, marginTop: 16 }}>
          <View style={{ flexDirection: "row", gap: 10 }}>
            {stat("Last paid", date(sub.last_date, "long"))}
            {stat("Next expected", date(sub.next_date, "long"))}
          </View>
          <View style={{ flexDirection: "row", gap: 10 }}>
            {stat("Payments seen", `${sub.evidence.count ?? "–"}${sub.evidence.first_date ? ` since ${date(sub.evidence.first_date)}` : ""}`)}
            {stat("Price range", `${money(sub.amount_min, sub.currency)} – ${money(sub.amount_max, sub.currency)}`)}
          </View>
        </View>

        {amounts.length > 1 && (
          <View style={{ marginTop: 18 }}>
            <T v="label" tone="muted" style={{ marginBottom: 8 }}>
              Recent amounts
            </T>
            <View style={{ flexDirection: "row", alignItems: "flex-end", height: 64, gap: 4 }}>
              {amounts.map((a, i) => (
                <View key={i} style={{ flex: 1, height: `${(a / maxAmount) * 100}%`, backgroundColor: c.accent, opacity: 0.6, borderTopLeftRadius: 4, borderTopRightRadius: 4 }} />
              ))}
            </View>
          </View>
        )}

        <Card style={{ marginTop: 18 }}>
          <Row
            title="Category"
            leading={cat ? <CategoryDot size="sm" icon={cat.icon ?? top?.icon} color={cat.color ?? top?.color} /> : undefined}
            trailing={
              <T v="small" tone={cat ? "text" : "faint"}>
                {cat ? idx.fullName(cat) : "None"}
              </T>
            }
            chevron
            onPress={() => setPicking(true)}
          />
        </Card>

        <View style={{ flexDirection: "row", gap: 12, marginTop: 18 }}>
          <Field label="Notice period (days)" style={{ flex: 1 }}>
            <Input value={form.notice} onChangeText={(notice) => setF({ ...form, notice })} keyboardType="number-pad" placeholder="30" />
          </Field>
          <Field label="Contract ends" style={{ flex: 1.2 }}>
            <DateField value={form.end} onChange={(end) => setF({ ...form, end })} placeholder="Open-ended" clearable />
          </Field>
        </View>
        <T v="caption" tone="faint" style={{ marginTop: -6, marginBottom: 14 }}>
          With both set, Tallied reminds you before the cancellation deadline{sub.cancellation_deadline ? ` (${date(sub.cancellation_deadline, "long")})` : ""}.
        </T>
        <Field label="Notes">
          <Input value={form.notes} onChangeText={(notes) => setF({ ...form, notes })} multiline />
        </Field>
        <Button
          title="Save"
          variant="primary"
          loading={save.isPending}
          disabled={!f}
          onPress={() => save.mutate({ notice_period_days: form.notice ? Number(form.notice) : null, contract_end: form.end, notes: form.notes }, { onSuccess: () => setF(null) })}
        />

        <View style={{ gap: 10, marginTop: 22 }}>
          {sub.status !== "cancelled" && <Button title="Cancellation letter" icon={FileText} onPress={() => setLetter(true)} />}
          {sub.status === "active" && <Button title="I cancelled it" onPress={() => save.mutate({ status: "cancelled" })} />}
          {(sub.status === "cancelled" || sub.status === "dismissed") && <Button title="Mark active" icon={Check} onPress={() => save.mutate({ status: "active" })} />}
          {sub.status !== "dismissed" && sub.status !== "detected" && (
            <Button title="Not a subscription" variant="ghost" onPress={() => save.mutate({ status: "dismissed" }, { onSuccess: () => router.back() })} />
          )}
        </View>
        <Card style={{ marginTop: 16 }}>
          <Row title="See all payments" trailing={<ChevronRight size={18} color={c.faint} />} onPress={() => router.push({ pathname: "/transactions", params: { q: `subscription:${sub.id}` } })} />
        </Card>
      </ScrollView>
      {letter && <CancelLetter sub={sub} onClose={() => setLetter(false)} />}
      {editing && <EditSubscription sub={sub} onClose={() => setEditing(false)} />}
      <CategoryPicker open={picking} onClose={() => setPicking(false)} value={sub.category_id} allowCreate={false} onPick={(p) => save.mutate({ category_id: p?.id ?? null })} />
    </>
  );
}

function EditSubscription({ sub, onClose }: { sub: Subscription; onClose: () => void }) {
  const [f, setF] = useState({ name: sub.name, interval: sub.interval, min: amountInput(sub.amount_min), max: amountInput(sub.amount_max), next: sub.next_date });
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () => patch(`/subscriptions/${sub.id}`, { name: f.name.trim(), interval: f.interval, amount_min: parseAmount(f.min), amount_max: parseAmount(f.max), next_date: f.next }),
    onSuccess: () => {
      refresh();
      toast("Saved");
      onClose();
    },
  });
  return (
    <Sheet open onClose={onClose} title="Edit subscription">
      <SheetBody>
        <Field label="Name">
          <Input value={f.name} onChangeText={(name) => setF({ ...f, name })} />
        </Field>
        <Field label="Interval">
          <Select value={f.interval} options={INTERVAL_OPTIONS} onChange={(interval) => interval && setF({ ...f, interval })} />
        </Field>
        <View style={{ flexDirection: "row", gap: 12 }}>
          <Field label="Lowest amount" style={{ flex: 1 }}>
            <Input value={f.min} onChangeText={(min) => setF({ ...f, min })} keyboardType="decimal-pad" />
          </Field>
          <Field label="Highest amount" style={{ flex: 1 }}>
            <Input value={f.max} onChangeText={(max) => setF({ ...f, max })} keyboardType="decimal-pad" />
          </Field>
        </View>
        <Field label="Next payment">
          <DateField value={f.next} onChange={(next) => setF({ ...f, next })} clearable />
        </Field>
        <ErrorNote error={save.error} />
        <Button title="Save" variant="primary" size="lg" loading={save.isPending} onPress={() => save.mutate()} />
      </SheetBody>
    </Sheet>
  );
}
