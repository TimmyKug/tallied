import { useMutation } from "@tanstack/react-query";
import { router, Stack } from "expo-router";
import { BellRing, Check, Plus, Repeat, ScanSearch, X } from "lucide-react-native";
import { useState } from "react";
import { View } from "react-native";
import { CurrencyNote } from "@/components/CurrencyNote";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, DateField, Divider, Empty, ErrorNote, ErrorState, Field, IconButton, Initials, Input, LoadingList, Money, Row, Screen, Select, Sheet, SheetBody, T } from "@/components/ui";
import { patch, post } from "@/lib/api";
import { useTotal } from "@/lib/currencies";
import { date, money, parseAmount, relDays, toNum } from "@/lib/format";
import { useLedgerRefresh, useSubscriptions } from "@/lib/queries";
import { INTERVAL, INTERVAL_OPTIONS } from "@/lib/subscriptions";
import { useTheme } from "@/lib/theme";
import type { Subscription } from "@/lib/types";

export default function Subscriptions() {
  const { c } = useTheme();
  const q = useSubscriptions();
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const fail = (e: unknown) => toast((e as Error).message, { tone: "neg" });
  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) => patch(`/subscriptions/${id}`, { status }),
    onSuccess: refresh,
    onError: fail,
  });
  const detect = useMutation({
    mutationFn: () => post<Subscription[]>("/subscriptions/detect"),
    onSuccess: (r) => {
      refresh();
      toast(r.length ? `Found ${r.length} new` : "Nothing new found");
    },
    onError: fail,
  });
  const data = q.data ?? [];
  const active = data.filter((s) => s.status === "active");
  const detected = data.filter((s) => s.status === "detected");
  const past = data.filter((s) => s.status === "cancelled");
  const { sum: monthly, missing } = useTotal(active.map((s) => [s.monthly_cost, s.currency]));

  return (
    <>
      <Stack.Screen
        options={{
          title: "",
          headerRight: () => (
            <View style={{ flexDirection: "row" }}>
              <IconButton icon={ScanSearch} label="Scan again" onPress={() => detect.mutate()} />
              <IconButton icon={Plus} label="Add a subscription" tone="accent" onPress={() => setAdding(true)} />
            </View>
          ),
        }}
      />
      <Screen
        title="Subscriptions"
        subtitle={
          active.length ? (
            <T v="small" tone="muted" style={{ marginTop: 4 }}>
              About <Money value={monthly} v="small" weight="semibold" /> a month, <Money value={monthly * 12} v="small" weight="semibold" /> a year.
            </T>
          ) : (
            "Contracts and recurring payments, found automatically."
          )
        }
        onRefresh={() => q.refetch()}
      >
        <CurrencyNote missing={missing} style={{ marginBottom: 12 }} />
        {detect.isPending && (
          <T v="small" tone="muted" style={{ marginBottom: 12 }}>
            Scanning your transactions…
          </T>
        )}
        {q.error && !q.data ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : q.isPending ? (
          <LoadingList rows={5} />
        ) : !data.length ? (
          <Card>
            <Empty icon={Repeat} title="No recurring payments found yet" action={<Button title="Scan now" icon={ScanSearch} loading={detect.isPending} onPress={() => detect.mutate()} />}>
              Tallied spots them once it has seen a few payments to the same payee at a regular interval.
            </Empty>
          </Card>
        ) : (
          <View style={{ gap: 14 }}>
            {detected.length > 0 && (
              <Card style={{ borderColor: c.accent + "55" }}>
                <CardHeader title={`${detected.length} new recurring payment${detected.length === 1 ? "" : "s"} found`} subtitle="Confirm the ones that are real subscriptions or contracts." />
                {detected.map((s, i) => (
                  <View key={s.id}>
                    {i > 0 && <Divider inset={16} />}
                    <Row
                      leading={<Initials name={s.name} />}
                      title={s.name}
                      subtitle={`${money(s.amount_max, s.currency)} ${INTERVAL[s.interval] ?? s.interval} · ${s.evidence.count ?? "?"} payments`}
                      onPress={() => router.push(`/subscriptions/${s.id}`)}
                      trailing={
                        <View style={{ flexDirection: "row", gap: 4 }}>
                          <IconButton icon={X} label="Not a subscription" onPress={() => setStatus.mutate({ id: s.id, status: "dismissed" })} />
                          <IconButton icon={Check} label="Confirm" tone="accent" filled onPress={() => setStatus.mutate({ id: s.id, status: "active" })} />
                        </View>
                      }
                    />
                  </View>
                ))}
              </Card>
            )}
            <SubList title="Active" subs={active} />
            <SubList title="Cancelled" subs={past} muted />
          </View>
        )}
      </Screen>
      {adding && <NewSubscription onClose={() => setAdding(false)} />}
    </>
  );
}

function SubList({ title, subs, muted }: { title: string; subs: Subscription[]; muted?: boolean }) {
  const { c } = useTheme();
  if (!subs.length) return null;
  return (
    <Card style={muted ? { opacity: 0.7 } : undefined}>
      <CardHeader title={title} />
      {subs.map((s, i) => {
        const priceChanged = toNum(s.amount_min) !== toNum(s.amount_max);
        return (
          <View key={s.id}>
            {i > 0 && <Divider inset={66} />}
            <Row
              leading={<Initials name={s.name} />}
              title={
                <View style={{ gap: 3 }}>
                  <T weight="medium" numberOfLines={1}>
                    {s.name}
                  </T>
                  {(priceChanged || s.cancellation_deadline) && (
                    <View style={{ flexDirection: "row", gap: 6, flexWrap: "wrap" }}>
                      {priceChanged && <Badge tone="warn">price changed</Badge>}
                      {s.cancellation_deadline && (
                        <Badge tone="accent">
                          <BellRing size={10} color={c.accent} /> cancel by {date(s.cancellation_deadline)}
                        </Badge>
                      )}
                    </View>
                  )}
                </View>
              }
              subtitle={`${INTERVAL[s.interval] ?? s.interval}${s.next_date && !muted ? ` · due ${relDays(s.next_date)}` : ""}`}
              onPress={() => router.push(`/subscriptions/${s.id}`)}
              trailing={
                <View style={{ alignItems: "flex-end" }}>
                  <Money value={s.amount_max} currency={s.currency} weight="semibold" />
                  {s.interval !== "month" && s.monthly_cost && (
                    <T v="caption" tone="faint">
                      {money(s.monthly_cost, s.currency)}/mo
                    </T>
                  )}
                </View>
              }
            />
          </View>
        );
      })}
    </Card>
  );
}

function NewSubscription({ onClose }: { onClose: () => void }) {
  const [f, setF] = useState({ name: "", amount: "", interval: "month", next_date: null as string | null });
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const create = useMutation({
    mutationFn: () => {
      const amount = parseAmount(f.amount);
      return post("/subscriptions", { name: f.name.trim(), interval: f.interval, amount_min: amount, amount_max: amount, next_date: f.next_date, status: "active" });
    },
    onSuccess: () => {
      refresh();
      toast("Subscription added");
      onClose();
    },
  });
  return (
    <Sheet open onClose={onClose} title="New subscription">
      <SheetBody>
        <T v="small" tone="muted" style={{ marginBottom: 12 }}>
          For a contract Tallied hasn't spotted yet. It's linked to payments once they come in.
        </T>
        <Field label="Name">
          <Input autoFocus value={f.name} onChangeText={(name) => setF({ ...f, name })} placeholder="Gym membership" />
        </Field>
        <View style={{ flexDirection: "row", gap: 12 }}>
          <Field label="Amount" style={{ flex: 1 }}>
            <Input value={f.amount} onChangeText={(amount) => setF({ ...f, amount })} keyboardType="decimal-pad" placeholder="29.90" />
          </Field>
          <Field label="Interval" style={{ flex: 1.2 }}>
            <Select value={f.interval} options={INTERVAL_OPTIONS} onChange={(interval) => interval && setF({ ...f, interval })} />
          </Field>
        </View>
        <Field label="Next payment">
          <DateField value={f.next_date} onChange={(next_date) => setF({ ...f, next_date })} placeholder="Optional" clearable />
        </Field>
        <ErrorNote error={create.error} />
        <Button title="Add subscription" variant="primary" size="lg" loading={create.isPending} disabled={!f.name.trim() || !f.amount} onPress={() => create.mutate()} />
      </SheetBody>
    </Sheet>
  );
}
