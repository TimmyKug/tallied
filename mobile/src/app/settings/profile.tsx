import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Stack } from "expo-router";
import { useState } from "react";
import { View } from "react-native";
import { useToast } from "@/components/toast";
import { CurrencySelect } from "@/components/CurrencySelect";
import { Button, Card, CardHeader, ErrorNote, Field, Input, Screen } from "@/components/ui";
import { patch, post } from "@/lib/api";
import { amountInput, parseAmount } from "@/lib/format";
import { useMe } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import type { User } from "@/lib/types";

export default function Profile() {
  const { data: me } = useMe();
  return (
    <>
      <Stack.Screen options={{ title: "" }} />
      <Screen title="Profile" subtitle={me?.username}>
        {me && <You me={me} />}
        {me && <Alerts me={me} />}
        <Password />
      </Screen>
    </>
  );
}

function You({ me }: { me: User }) {
  const qc = useQueryClient();
  const toast = useToast();
  const { numbers } = useTheme();
  const [name, setName] = useState(me.name);
  const [currency, setCurrency] = useState(me.currency);
  const save = useMutation({
    // The number format also sets the language the server uses for push notifications.
    mutationFn: () => patch("/auth/me", { name, currency: currency === me.currency ? undefined : currency, locale: (numbers || Intl.DateTimeFormat().resolvedOptions().locale).startsWith("de") ? "de" : "en" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["me"] });
      toast("Saved");
    },
  });
  return (
    <Card>
      <CardHeader title="You" />
      <View style={{ paddingHorizontal: 18, paddingBottom: 18 }}>
        <Field label="Name">
          <Input value={name} onChangeText={setName} />
        </Field>
        <Field label="Main currency">
          <CurrencySelect value={currency} onChange={setCurrency} />
        </Field>
        <ErrorNote error={save.error} />
        <Button title="Save" variant="primary" loading={save.isPending} onPress={() => save.mutate()} />
      </View>
    </Card>
  );
}

/** Thresholds the server's checks read from the user's settings. */
function Alerts({ me }: { me: User }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [f, setF] = useState({
    forecast_min_balance: amountInput((me.settings.forecast_min_balance as string | null) ?? ""),
    notify_min_amount: amountInput((me.settings.notify_min_amount as string | null) ?? ""),
  });
  const save = useMutation({
    mutationFn: () =>
      patch("/auth/me", {
        settings: {
          forecast_min_balance: parseAmount(f.forecast_min_balance) || null,
          notify_min_amount: parseAmount(f.notify_min_amount) || null,
        },
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["me"] });
      toast("Saved");
    },
  });
  return (
    <Card style={{ marginTop: 16 }}>
      <CardHeader title="Alerts" subtitle="Where notifications go is set under Notifications." />
      <View style={{ paddingHorizontal: 18, paddingBottom: 18 }}>
        <Field label="Warn when my balance may drop below" hint="Checked daily against the 30-day forecast. Empty: off.">
          <Input keyboardType="decimal-pad" placeholder="e.g. 200" value={f.forecast_min_balance} onChangeText={(v) => setF({ ...f, forecast_min_balance: v })} />
        </Field>
        <Field label="Notify about transactions from" hint="Smaller ones aren't announced (they still appear in Transactions). Empty: all.">
          <Input keyboardType="decimal-pad" placeholder="e.g. 50" value={f.notify_min_amount} onChangeText={(v) => setF({ ...f, notify_min_amount: v })} />
        </Field>
        <ErrorNote error={save.error} />
        <Button title="Save" variant="primary" loading={save.isPending} onPress={() => save.mutate()} />
      </View>
    </Card>
  );
}

function Password() {
  const toast = useToast();
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const change = useMutation({
    mutationFn: () => post("/auth/password", pw),
    onSuccess: () => {
      setPw({ current_password: "", new_password: "" });
      toast("Password changed");
    },
  });
  return (
    <Card style={{ marginTop: 16 }}>
      <CardHeader title="Password" />
      <View style={{ paddingHorizontal: 18, paddingBottom: 18 }}>
        <Field label="Current password">
          <Input secureTextEntry autoComplete="current-password" value={pw.current_password} onChangeText={(v) => setPw({ ...pw, current_password: v })} />
        </Field>
        <Field label="New password" hint="At least 10 characters.">
          <Input secureTextEntry autoComplete="new-password" value={pw.new_password} onChangeText={(v) => setPw({ ...pw, new_password: v })} />
        </Field>
        <ErrorNote error={change.error} />
        <Button title="Change password" loading={change.isPending} disabled={!pw.current_password || pw.new_password.length < 10} onPress={() => change.mutate()} />
      </View>
    </Card>
  );
}
