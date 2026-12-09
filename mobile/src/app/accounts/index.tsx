import { useMutation } from "@tanstack/react-query";
import { router, Stack } from "expo-router";
import { CreditCard, Landmark, PiggyBank, Plus, Wallet } from "lucide-react-native";
import { useState } from "react";
import { View } from "react-native";
import { useToast } from "@/components/toast";
import { Button, Card, ColorPicker, DateField, Empty, ErrorNote, ErrorState, Field, IconButton, Input, LoadingList, Money, Screen, Select, Sheet, SheetBody, T } from "@/components/ui";
import { post } from "@/lib/api";
import { ACCOUNT_COLORS, ACCOUNT_GROUPS, maskIban, ROLE_LABELS, typeForRole } from "@/lib/accounts";
import { date, isOwn, parseAmount, toNum } from "@/lib/format";
import { useAccounts, useLedgerRefresh } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import type { Account } from "@/lib/types";

const ICONS = [Landmark, PiggyBank, CreditCard, Wallet];

function subtitle(a: Account) {
  return maskIban(a.iban) ?? (a.valued_at ? `Market value · ${date(a.valued_at)}` : (ROLE_LABELS[a.role ?? ""] ?? a.type));
}

export default function Accounts() {
  const { c } = useTheme();
  const q = useAccounts();
  const [adding, setAdding] = useState(false);
  const own = (q.data ?? []).filter((a) => isOwn(a.type));
  const total = own.filter((a) => a.include_in_net_worth).reduce((s, a) => s + toNum(a.balance), 0);

  return (
    <>
      <Stack.Screen options={{ title: "", headerRight: () => <IconButton icon={Plus} label="Add account" tone="accent" onPress={() => setAdding(true)} /> }} />
      <Screen
        title="Accounts"
        subtitle={own.length ? <T v="small" tone="muted">Together <Money value={total} v="small" weight="semibold" /></T> : undefined}
        onRefresh={() => q.refetch()}
      >
        {q.error && !q.data ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : q.isPending ? (
          <LoadingList rows={4} />
        ) : !own.length ? (
          <Card>
            <Empty icon={Landmark} title="No accounts yet" action={<Button title="Add your first account" variant="primary" onPress={() => setAdding(true)} />}>
              Accounts are also created automatically when you import a statement or connect a bank.
            </Empty>
          </Card>
        ) : (
          ACCOUNT_GROUPS.map((g, gi) => {
            const list = own.filter(g.match);
            if (!list.length) return null;
            const Icon = ICONS[gi];
            const sum = list.filter((a) => a.include_in_net_worth).reduce((s, a) => s + toNum(a.balance), 0);
            return (
              <View key={g.title} style={{ marginBottom: 22 }}>
                <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginBottom: 10, paddingHorizontal: 4 }}>
                  <Icon size={15} color={c.muted} />
                  <T v="label" tone="muted" style={{ flex: 1 }}>
                    {g.title}
                  </T>
                  <Money value={sum} v="caption" tone="faint" />
                </View>
                <View style={{ gap: 10 }}>
                  {list.map((a) => (
                    <Card key={a.id} onPress={() => router.push(`/accounts/${a.id}`)} style={{ overflow: "hidden", padding: 18, paddingTop: 20 }}>
                      <View style={{ position: "absolute", top: 0, left: 0, right: 0, height: 4, backgroundColor: a.color ?? c.faint }} />
                      <View style={{ flexDirection: "row", alignItems: "flex-start" }}>
                        <View style={{ flex: 1 }}>
                          <T v="title" numberOfLines={1}>
                            {a.name}
                          </T>
                          <T v="caption" tone="faint" style={{ marginTop: 2 }}>
                            {subtitle(a)}
                          </T>
                        </View>
                        {!a.active && (
                          <T v="caption" tone="faint">
                            closed
                          </T>
                        )}
                      </View>
                      <Money value={a.balance} currency={a.currency} v="display" tone={toNum(a.balance) < 0 ? "neg" : "text"} style={{ marginTop: 16 }} />
                    </Card>
                  ))}
                </View>
              </View>
            );
          })
        )}
      </Screen>
      <NewAccount open={adding} onClose={() => setAdding(false)} />
    </>
  );
}

function NewAccount({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [f, setF] = useState({ name: "", kind: "checking", iban: "", opening_balance: "0", opening_date: null as string | null, color: ACCOUNT_COLORS[0] });
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const create = useMutation({
    mutationFn: () =>
      post<Account>("/accounts", {
        name: f.name.trim(),
        type: typeForRole(f.kind),
        role: f.kind,
        iban: f.iban.replace(/\s/g, "") || null,
        opening_balance: parseAmount(f.opening_balance) || "0",
        opening_date: f.opening_date,
        color: f.color,
      }),
    onSuccess: () => {
      refresh();
      toast("Account added");
      setF({ ...f, name: "", iban: "", opening_balance: "0" });
      onClose();
    },
  });
  return (
    <Sheet open={open} onClose={onClose} title="New account">
      <SheetBody>
        <Field label="Name">
          <Input autoFocus value={f.name} onChangeText={(name) => setF({ ...f, name })} placeholder="Everyday account" />
        </Field>
        <Field label="Kind">
          <Select value={f.kind} options={Object.entries(ROLE_LABELS).map(([value, label]) => ({ value, label }))} onChange={(kind) => kind && setF({ ...f, kind })} title="Kind of account" />
        </Field>
        <Field label="IBAN" hint="Lets imports and transfers find this account.">
          <Input value={f.iban} onChangeText={(iban) => setF({ ...f, iban: iban.toUpperCase() })} placeholder="Optional" autoCapitalize="characters" autoCorrect={false} />
        </Field>
        <View style={{ flexDirection: "row", gap: 12 }}>
          <Field label="Opening balance" style={{ flex: 1 }}>
            <Input value={f.opening_balance} onChangeText={(opening_balance) => setF({ ...f, opening_balance })} keyboardType="numbers-and-punctuation" />
          </Field>
          <Field label="As of" style={{ flex: 1.2 }}>
            <DateField value={f.opening_date} onChange={(opening_date) => setF({ ...f, opening_date })} placeholder="Optional" clearable />
          </Field>
        </View>
        <Field label="Colour">
          <ColorPicker value={f.color} onChange={(color) => setF({ ...f, color })} colors={ACCOUNT_COLORS} />
        </Field>
        <ErrorNote error={create.error} />
        <Button title="Add account" variant="primary" size="lg" loading={create.isPending} disabled={!f.name.trim()} onPress={() => create.mutate()} />
      </SheetBody>
    </Sheet>
  );
}
