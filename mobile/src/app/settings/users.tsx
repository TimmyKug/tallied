import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Stack } from "expo-router";
import { Plus, Trash2 } from "lucide-react-native";
import { useState } from "react";
import { View } from "react-native";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, Divider, ErrorNote, Field, IconButton, Initials, Input, Row, Screen, Sheet, SheetBody, T, ToggleRow, ErrorState } from "@/components/ui";
import { del, get, patch, post } from "@/lib/api";
import { confirm } from "@/lib/confirm";
import { date, timeAgo } from "@/lib/format";
import { useMe } from "@/lib/queries";

type UserRow = { id: number; username: string; name: string; is_admin: boolean; has_password: boolean; created_at: string; last_seen: string | null };

export default function Users() {
  const { data: me } = useMe();
  const users = useQuery({ queryKey: ["users"], queryFn: () => get<UserRow[]>("/users") });
  const [editing, setEditing] = useState<UserRow | "new" | null>(null);
  return (
    <>
      <Stack.Screen options={{ title: "", headerRight: () => <IconButton icon={Plus} label="Add user" tone="accent" onPress={() => setEditing("new")} /> }} />
      <Screen title="Users" subtitle="Everyone has their own, separate finances. Admins manage users and the FinTS product ID." onRefresh={() => users.refetch()}>
        {users.error ? <ErrorState error={users.error} onRetry={() => users.refetch()} /> : null}
        <Card>
          {users.data?.map((u, i) => (
            <View key={u.id}>
              {i > 0 && <Divider inset={66} />}
              <Row
                leading={<Initials name={u.name || u.username} />}
                title={
                  <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                    <T weight="medium">{u.username}</T>
                    {u.is_admin && <Badge tone="pos">admin</Badge>}
                    {u.id === me?.id && <Badge>you</Badge>}
                    {!u.has_password && <Badge tone="warn">no password</Badge>}
                  </View>
                }
                subtitle={`${u.name ? `${u.name} · ` : ""}created ${date(u.created_at)} · ${u.last_seen ? `seen ${timeAgo(u.last_seen)}` : "never signed in"}`}
                chevron
                onPress={() => setEditing(u)}
              />
            </View>
          ))}
        </Card>
      </Screen>
      <UserEditor value={editing} self={editing !== "new" && editing?.id === me?.id} onClose={() => setEditing(null)} />
    </>
  );
}

function UserEditor({ value, self, onClose }: { value: UserRow | "new" | null; self: boolean; onClose: () => void }) {
  const user = value && value !== "new" ? value : undefined;
  const blank = { username: user?.username ?? "", name: user?.name ?? "", password: "", is_admin: user?.is_admin ?? false };
  const [f, setF] = useState(blank);
  const [shown, setShown] = useState(value);
  if (value !== shown) {
    setShown(value);
    setF(blank);
  }
  const qc = useQueryClient();
  const toast = useToast();
  const done = (msg: string) => {
    qc.invalidateQueries({ queryKey: ["users"] });
    toast(msg);
    onClose();
  };
  const save = useMutation({
    mutationFn: () => (user ? patch(`/users/${user.id}`, { username: f.username, name: f.name, is_admin: f.is_admin, ...(f.password ? { password: f.password } : {}) }) : post("/users", f)),
    onSuccess: () => done(user ? "Saved" : "User added"),
  });
  const remove = useMutation({ mutationFn: () => del(`/users/${user?.id}`), onSuccess: () => done("User deleted") });
  return (
    <Sheet open={!!value} onClose={onClose} title={user ? `Edit ${user.username}` : "Add user"} fill>
      <SheetBody>
        <Field label="Username">
          <Input autoCapitalize="none" autoCorrect={false} value={f.username} onChangeText={(username) => setF({ ...f, username })} />
        </Field>
        <Field label="Name">
          <Input value={f.name} onChangeText={(name) => setF({ ...f, name })} />
        </Field>
        <Field label={user ? "New password" : "Password"} hint={user ? (self ? "Empty: keep it." : "Empty: keep it. Setting one signs them out everywhere.") : "At least 10 characters. They can change it in their profile."}>
          <Input secureTextEntry autoComplete="new-password" value={f.password} onChangeText={(password) => setF({ ...f, password })} />
        </Field>
        <Card style={{ marginBottom: 14 }}>
          <ToggleRow title="Admin" subtitle="Manages users and the FinTS product ID" value={f.is_admin} onValueChange={(is_admin) => setF({ ...f, is_admin })} />
        </Card>
        <ErrorNote error={save.error || remove.error} />
        <Button title={user ? "Save" : "Add user"} variant="primary" size="lg" loading={save.isPending} disabled={!f.username.trim() || (!user && f.password.length < 10)} onPress={() => save.mutate()} />
        {user && !self && (
          <Button
            title="Delete user"
            icon={Trash2}
            variant="danger"
            style={{ marginTop: 10 }}
            onPress={async () => {
              if (await confirm(`Delete ${user.username}?`, "All their data is deleted too. This can't be undone.")) remove.mutate();
            }}
          />
        )}
      </SheetBody>
    </Sheet>
  );
}
