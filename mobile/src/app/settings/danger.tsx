import { useMutation, useQueryClient } from "@tanstack/react-query";
import { router, Stack } from "expo-router";
import { Trash2 } from "lucide-react-native";
import { useState } from "react";
import { View } from "react-native";
import { useToast } from "@/components/toast";
import { Button, Card, CardHeader, ErrorNote, Field, Input, Screen } from "@/components/ui";
import { post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useMe } from "@/lib/queries";

const pad = { paddingHorizontal: 18, paddingBottom: 18 };

export default function Danger() {
  const { data: me } = useMe();
  const username = me?.username ?? "";
  return (
    <>
      <Stack.Screen options={{ title: "" }} />
      <Screen title="Start over" subtitle="Export your data in Settings first if you might want it back. Neither of these can be undone.">
        <Reset username={username} />
        <DeleteAccount username={username} />
      </Screen>
    </>
  );
}

function Reset({ username }: { username: string }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [text, setText] = useState("");
  const reset = useMutation({
    mutationFn: () => post("/auth/me/reset", { confirm: text }),
    onSuccess: () => {
      qc.invalidateQueries();
      toast("All data deleted. You're starting fresh.");
      router.dismissAll();
    },
  });
  return (
    <Card>
      <CardHeader
        title="Reset all data"
        subtitle="Deletes all accounts, transactions, imports, budgets, subscriptions, rules, tags and bank connections, and resets categories to the defaults. Your login, password, API tokens and notification settings stay."
      />
      <View style={pad}>
        <Field label={`Type ${username} to confirm`}>
          <Input autoCapitalize="none" autoCorrect={false} value={text} onChangeText={setText} />
        </Field>
        <ErrorNote error={reset.error} />
        <Button title="Delete everything" variant="danger" icon={Trash2} loading={reset.isPending} disabled={!username || text.trim().toLowerCase() !== username.toLowerCase()} onPress={() => reset.mutate()} />
      </View>
    </Card>
  );
}

function DeleteAccount({ username }: { username: string }) {
  const { signOut } = useAuth();
  const [f, setF] = useState({ confirm: "", password: "" });
  const remove = useMutation({
    mutationFn: () => post("/auth/me/delete", f),
    // The server has deleted the token with the account; just forget it here.
    onSuccess: () => signOut(),
  });
  return (
    <Card style={{ marginTop: 16 }}>
      <CardHeader title="Delete account" subtitle="Deletes this account and everything in it: all data, API tokens, notification channels and the activity log. You'll be signed out." />
      <View style={pad}>
        <Field label={`Type ${username} to confirm`}>
          <Input autoCapitalize="none" autoCorrect={false} value={f.confirm} onChangeText={(confirm) => setF({ ...f, confirm })} />
        </Field>
        <Field label="Password">
          <Input secureTextEntry autoComplete="current-password" value={f.password} onChangeText={(password) => setF({ ...f, password })} />
        </Field>
        <ErrorNote error={remove.error} />
        <Button title="Delete my account" variant="danger" icon={Trash2} loading={remove.isPending} disabled={!username || f.confirm.trim().toLowerCase() !== username.toLowerCase() || !f.password} onPress={() => remove.mutate()} />
      </View>
    </Card>
  );
}
