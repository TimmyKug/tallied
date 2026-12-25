import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { View } from "react-native";
import { useToast } from "@/components/toast";
import { Button, ColorPicker, DateField, ErrorNote, Field, Input, Select, Sheet, SheetBody } from "@/components/ui";
import { ACCOUNT_COLORS, ROLE_LABELS, typeForRole } from "@/lib/accounts";
import { post } from "@/lib/api";
import { mainCurrency, parseAmount } from "@/lib/format";
import { useLedgerRefresh } from "@/lib/queries";
import type { Account } from "@/lib/types";

export function NewAccount({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated?: (a: Account) => void }) {
  const [f, setF] = useState({ name: "", kind: "checking", iban: "", currency: mainCurrency(), opening_balance: "0", opening_date: null as string | null, color: ACCOUNT_COLORS[0] });
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const create = useMutation({
    mutationFn: () =>
      post<Account>("/accounts", {
        name: f.name.trim(),
        type: typeForRole(f.kind),
        role: f.kind,
        iban: f.iban.replace(/\s/g, "") || null,
        currency: f.currency,
        opening_balance: parseAmount(f.opening_balance) || "0",
        opening_date: f.opening_date,
        color: f.color,
      }),
    onSuccess: (a) => {
      refresh();
      onCreated?.(a);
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
        <Field label="Currency">
          <Input value={f.currency} onChangeText={(currency) => setF({ ...f, currency: currency.toUpperCase() })} maxLength={3} autoCapitalize="characters" autoCorrect={false} />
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
        <Button title="Add account" variant="primary" size="lg" loading={create.isPending} disabled={!f.name.trim() || f.currency.length !== 3} onPress={() => create.mutate()} />
      </SheetBody>
    </Sheet>
  );
}
