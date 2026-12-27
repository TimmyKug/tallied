import { useMutation, useQuery } from "@tanstack/react-query";
import { router, Stack, useLocalSearchParams } from "expo-router";
import { Archive, Eraser, Merge, Pencil, Trash2 } from "lucide-react-native";
import { useState } from "react";
import { View } from "react-native";
import { BalanceArea } from "@/components/charts";
import { Holdings } from "@/components/Holdings";
import { useToast } from "@/components/toast";
import { TxList } from "@/components/TxList";
import { CurrencySelect } from "@/components/CurrencySelect";
import { Button, Card, ColorPicker, DateField, Divider, Dot, ErrorNote, Field, IconButton, Input, Money, Segmented, Select, Sheet, SheetBody, Skeleton, T, ToggleRow } from "@/components/ui";
import { del, get, patch, post } from "@/lib/api";
import { ACCOUNT_COLORS, maskIban, ROLE_LABELS, typeForRole } from "@/lib/accounts";
import { confirm } from "@/lib/confirm";
import { amountInput, date, isOwn, parseAmount, toNum, todayIso } from "@/lib/format";
import { useAccounts, useLedgerRefresh } from "@/lib/queries";
import type { Account } from "@/lib/types";

const RANGES = [
  { value: "90", label: "3M" },
  { value: "365", label: "1Y" },
  { value: "3650", label: "All" },
];

export default function AccountDetail() {
  const id = Number(useLocalSearchParams<{ id: string }>().id);
  const [range, setRange] = useState("365");
  const [editing, setEditing] = useState(false);
  const account = useQuery({ queryKey: ["account", id], queryFn: () => get<Account>(`/accounts/${id}`) });
  const [now] = useState(() => Date.now());
  const start = todayIso(new Date(now - Number(range) * 86400000));
  const history = useQuery({
    queryKey: ["account", id, "history", range],
    queryFn: () => get<{ date: string; balance: string }[]>(`/accounts/${id}/history`, { start }),
  });
  const a = account.data;

  const header = (
    <View style={{ paddingTop: 4 }}>
      {!a ? (
        <Skeleton height={90} width={260} />
      ) : (
        <>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
            <Dot color={a.color} />
            <T v="small" tone="muted" numberOfLines={1} style={{ flexShrink: 1 }}>
              {a.name}
            </T>
            {maskIban(a.iban) && (
              <T v="caption" tone="faint" style={{ fontFamily: "monospace" }}>
                {maskIban(a.iban)}
              </T>
            )}
          </View>
          <Money value={a.balance} currency={a.currency} v="hero" tone={toNum(a.balance) < 0 ? "neg" : "text"} style={{ marginTop: 6 }} />
          {a.valued_at && (
            <T v="small" tone="muted" style={{ marginTop: 4 }}>
              Market value on {date(a.valued_at, "long")}
            </T>
          )}
          {!a.active && (
            <T v="small" tone="warn" style={{ marginTop: 4 }}>
              This account is closed.
            </T>
          )}
        </>
      )}
      {a && (a.role === "depot" || a.valued_at) && <Holdings account={a} />}
      {a && !a.valued_at && (
        <Card style={{ marginTop: 16, paddingBottom: 12 }}>
          <View style={{ flexDirection: "row", alignItems: "center", padding: 16, paddingBottom: 6 }}>
            <T v="title" style={{ flex: 1 }}>
              Balance
            </T>
            <Segmented value={range} onChange={setRange} options={RANGES} style={{ width: 150 }} />
          </View>
          <View style={{ paddingHorizontal: 8 }}>
            {history.data ? (
              <BalanceArea id={`acct-${id}`} color={a.color ?? undefined} currency={a.currency} data={history.data.map((p) => ({ date: p.date, value: toNum(p.balance) }))} />
            ) : (
              <Skeleton height={200} />
            )}
          </View>
        </Card>
      )}
      <T v="overline" tone="faint" style={{ marginTop: 22, marginBottom: -4, paddingHorizontal: 4 }}>
        Activity
      </T>
    </View>
  );

  return (
    <>
      <Stack.Screen options={{ title: "", headerRight: () => (a ? <IconButton icon={Pencil} label="Edit account" onPress={() => setEditing(true)} /> : null) }} />
      <TxList q="" params={{ account_id: id }} header={header} showAccount={false} account={id} emptyText="No transactions in this account yet." />
      {a && editing && <EditAccount account={a} onClose={() => setEditing(false)} />}
    </>
  );
}

function EditAccount({ account, onClose }: { account: Account; onClose: () => void }) {
  const [f, setF] = useState({
    name: account.name,
    role: account.role ?? "other",
    iban: account.iban ?? "",
    currency: account.currency,
    opening_balance: amountInput(account.opening_balance),
    opening_date: account.opening_date,
    color: account.color ?? ACCOUNT_COLORS[0],
    include: account.include_in_net_worth,
    notes: account.notes,
  });
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const fail = (e: unknown) => toast((e as Error).message, { tone: "neg" });
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => patch(`/accounts/${account.id}`, body),
    onSuccess: () => {
      refresh();
      toast("Saved");
      onClose();
    },
  });
  const reset = useMutation({
    mutationFn: () => post<{ deleted: number }>(`/accounts/${account.id}/reset`),
    onSuccess: (r) => {
      refresh();
      toast(`Account reset: ${r.deleted} transactions deleted`);
      onClose();
    },
    onError: fail,
  });
  const { data: accounts } = useAccounts();
  const targets = (accounts ?? []).filter((x) => isOwn(x.type) && x.id !== account.id && x.currency === account.currency);
  const [target, setTarget] = useState<number | null>(null);
  const merge = useMutation({
    mutationFn: () => post<Account>(`/accounts/${account.id}/merge-into/${target}`),
    onSuccess: (a) => {
      refresh();
      toast(`Merged into ${a.name}`);
      onClose();
      router.replace(`/accounts/${a.id}`);
    },
    onError: fail,
  });
  const remove = useMutation({
    mutationFn: () => del(`/accounts/${account.id}`),
    onSuccess: () => {
      refresh();
      toast("Account deleted");
      onClose();
      router.back();
    },
    onError: fail,
  });
  // Changing the kind between asset/liability/cash isn't allowed by the API; offer roles of the same type.
  const roles = Object.entries(ROLE_LABELS).filter(([r]) => typeForRole(r) === account.type || (account.type === "asset" && typeForRole(r) === "asset"));
  return (
    <Sheet open onClose={onClose} title="Edit account" fill>
      <SheetBody>
        <Field label="Name">
          <Input value={f.name} onChangeText={(name) => setF({ ...f, name })} />
        </Field>
        {isOwn(account.type) && roles.length > 1 && (
          <Field label="Kind">
            <Select value={f.role} options={roles.map(([value, label]) => ({ value, label }))} onChange={(role) => role && setF({ ...f, role })} />
          </Field>
        )}
        <Field label="IBAN">
          <Input value={f.iban} onChangeText={(iban) => setF({ ...f, iban: iban.toUpperCase() })} autoCapitalize="characters" autoCorrect={false} />
        </Field>
        <Field label="Currency" hint={f.currency !== account.currency ? `Its amounts stay as they are and count as ${f.currency} from now on.` : undefined}>
          <CurrencySelect value={f.currency} onChange={(currency) => setF({ ...f, currency })} />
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
        <Field label="Notes">
          <Input value={f.notes} onChangeText={(notes) => setF({ ...f, notes })} multiline />
        </Field>
        <Card style={{ marginBottom: 14 }}>
          <ToggleRow title="Count in net worth" value={f.include} onValueChange={(include) => setF({ ...f, include })} />
        </Card>
        <ErrorNote error={save.error} />
        <Button
          title="Save"
          variant="primary"
          size="lg"
          loading={save.isPending}
          onPress={() =>
            save.mutate({
              name: f.name.trim(),
              role: isOwn(account.type) ? f.role : undefined,
              iban: f.iban.replace(/\s/g, "") || null,
              currency: f.currency === account.currency ? undefined : f.currency,
              opening_balance: parseAmount(f.opening_balance || "0"),
              opening_date: f.opening_date,
              color: f.color,
              include_in_net_worth: f.include,
              notes: f.notes,
            })
          }
        />
        <Divider />
        {isOwn(account.type) && targets.length > 0 && (
          <View style={{ marginTop: 20 }}>
            <Field label="Same bank account as" hint="For an account that is here twice, e.g. from Finanzguru and from the bank connection. Transactions both have are merged; categories, tags and notes stay.">
              <Select value={target} options={targets.map((x) => ({ value: x.id, label: x.name }))} onChange={setTarget} />
            </Field>
            <Button
              title="Merge accounts"
              icon={Merge}
              disabled={target === null}
              loading={merge.isPending}
              onPress={async () => {
                const name = targets.find((x) => x.id === target)?.name;
                if (await confirm(`Merge into “${name}”?`, `All transactions move there and “${account.name}” is removed. This can't be undone.`, "Merge")) merge.mutate();
              }}
            />
          </View>
        )}
        <View style={{ gap: 10, marginTop: 16 }}>
          <Button title={account.active ? "Close account" : "Reopen account"} icon={Archive} onPress={() => save.mutate({ active: !account.active })} />
          {isOwn(account.type) && (
            <>
              <Button
                title="Reset account"
                icon={Eraser}
                variant="ghost"
                loading={reset.isPending}
                onPress={async () => {
                  if (
                    await confirm(
                      `Reset “${account.name}”?`,
                      "This deletes every transaction of this account (a transfer stays in the other account if that has its own booking of it), forgets its imports so the files can be imported again, and clears the opening balance. The account itself stays.",
                      "Reset",
                    )
                  )
                    reset.mutate();
                }}
              />
              <T v="caption" tone="faint" center>
                Reset deletes all its transactions so you can import from scratch.
              </T>
            </>
          )}
          <Button
            title="Delete account"
            icon={Trash2}
            variant="danger"
            loading={remove.isPending}
            onPress={async () => {
              if (await confirm(`Delete “${account.name}”?`, "Only possible for accounts without transactions. Close it instead to keep its history.")) remove.mutate();
            }}
          />
        </View>
      </SheetBody>
    </Sheet>
  );
}
