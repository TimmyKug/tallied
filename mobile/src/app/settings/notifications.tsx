import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Stack } from "expo-router";
import { Bell, Plus, Send, Trash2 } from "lucide-react-native";
import { useState } from "react";
import { View } from "react-native";
import { useToast } from "@/components/toast";
import { Button, Card, Chip, Divider, Empty, ErrorNote, Field, IconButton, Input, Row, Screen, Segmented, Sheet, SheetBody, T, ToggleRow } from "@/components/ui";
import { del, get, post, put } from "@/lib/api";
import { confirm } from "@/lib/confirm";
import { useMeta } from "@/lib/queries";

type Channel = { id: number; kind: "ntfy" | "webhook"; name: string; config: Record<string, string>; events: string[]; enabled: boolean };

export default function Notifications() {
  const channels = useQuery({ queryKey: ["channels"], queryFn: () => get<Channel[]>("/channels") });
  const [editing, setEditing] = useState<Partial<Channel> | null>(null);
  const toast = useToast();
  const test = useMutation({
    mutationFn: (id: number) => post(`/channels/${id}/test`),
    onSuccess: () => toast("Test sent"),
    onError: (e) => toast((e as Error).message, { tone: "neg" }),
  });
  const add = () => setEditing({ kind: "ntfy", name: "Phone", config: { url: "" }, events: [], enabled: true });
  return (
    <>
      <Stack.Screen options={{ title: "", headerRight: () => <IconButton icon={Plus} label="Add channel" tone="accent" onPress={add} /> }} />
      <Screen title="Notifications" subtitle="Push alerts to your phone with ntfy, or to any webhook. Everything also shows up under the bell." onRefresh={() => channels.refetch()}>
        {channels.data && !channels.data.length ? (
          <Card>
            <Empty icon={Bell} title="No channels yet" action={<Button title="Add a channel" variant="primary" icon={Plus} onPress={add} />}>
              ntfy is a free push app: subscribe to a topic in it, then paste the topic URL here.
            </Empty>
          </Card>
        ) : (
          <Card>
            {channels.data?.map((ch, i) => (
              <View key={ch.id} style={!ch.enabled ? { opacity: 0.5 } : undefined}>
                {i > 0 && <Divider inset={56} />}
                <Row
                  icon={Bell}
                  title={ch.name}
                  subtitle={`${ch.kind} · ${ch.events.length ? `${ch.events.length} event types` : "all events"}${ch.enabled ? "" : " · off"}`}
                  onPress={() => setEditing(ch)}
                  trailing={<Button title="Test" size="sm" icon={Send} loading={test.isPending && test.variables === ch.id} onPress={() => test.mutate(ch.id)} />}
                />
              </View>
            ))}
          </Card>
        )}
      </Screen>
      <ChannelEditor value={editing} onClose={() => setEditing(null)} />
    </>
  );
}

function ChannelEditor({ value, onClose }: { value: Partial<Channel> | null; onClose: () => void }) {
  const { data: meta } = useMeta();
  const [f, setF] = useState(value);
  const [shown, setShown] = useState(value);
  if (value !== shown) {
    setShown(value);
    setF(value);
  }
  const qc = useQueryClient();
  const toast = useToast();
  const done = () => {
    qc.invalidateQueries({ queryKey: ["channels"] });
    onClose();
  };
  const save = useMutation({
    mutationFn: () => (f?.id ? put(`/channels/${f.id}`, f) : post("/channels", f)),
    onSuccess: () => {
      toast("Saved");
      done();
    },
  });
  const remove = useMutation({ mutationFn: () => del(`/channels/${f?.id}`), onSuccess: done });
  const setConfig = (k: string, v: string) => f && setF({ ...f, config: { ...f.config, [k]: v } });
  return (
    <Sheet open={!!value} onClose={onClose} title={f?.id ? "Edit channel" : "New channel"} fill>
      {f && (
        <SheetBody>
          <Field label="Type">
            <Segmented
              value={f.kind ?? "ntfy"}
              onChange={(kind) => setF({ ...f, kind })}
              options={[
                { value: "ntfy", label: "ntfy" },
                { value: "webhook", label: "Webhook" },
              ]}
            />
          </Field>
          <Field label="Name">
            <Input value={f.name ?? ""} onChangeText={(name) => setF({ ...f, name })} />
          </Field>
          <Field label={f.kind === "ntfy" ? "Topic URL" : "Webhook URL"} hint={f.kind === "ntfy" ? "e.g. https://ntfy.example.org/my-money-topic" : "Receives JSON; signed with X-Tallied-Signature if a secret is set."}>
            <Input value={f.config?.url ?? ""} onChangeText={(v) => setConfig("url", v)} autoCapitalize="none" autoCorrect={false} keyboardType="url" placeholder="https://…" />
          </Field>
          {f.kind === "ntfy" ? (
            <Field label="Access token" hint="Optional, for protected topics.">
              <Input secureTextEntry value={f.config?.token ?? ""} onChangeText={(v) => setConfig("token", v)} autoCapitalize="none" />
            </Field>
          ) : (
            <Field label="Signing secret">
              <Input secureTextEntry value={f.config?.secret ?? ""} onChangeText={(v) => setConfig("secret", v)} autoCapitalize="none" />
            </Field>
          )}
          <Field label="Send" hint="None selected means everything.">
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
              {Object.entries(meta?.event_types ?? {}).map(([k, label]) => {
                const on = !!f.events?.includes(k);
                return <Chip key={k} label={label} selected={on} onPress={() => setF({ ...f, events: on ? (f.events ?? []).filter((x) => x !== k) : [...(f.events ?? []), k] })} />;
              })}
            </View>
          </Field>
          <Card style={{ marginBottom: 14 }}>
            <ToggleRow title="Enabled" value={!!f.enabled} onValueChange={(enabled) => setF({ ...f, enabled })} />
          </Card>
          <ErrorNote error={save.error || remove.error} />
          <Button title="Save" variant="primary" size="lg" loading={save.isPending} disabled={!f.name?.trim() || !f.config?.url} onPress={() => save.mutate()} />
          {f.id && (
            <Button
              title="Delete channel"
              icon={Trash2}
              variant="danger"
              style={{ marginTop: 10 }}
              onPress={async () => {
                if (await confirm(`Delete “${f.name}”?`)) remove.mutate();
              }}
            />
          )}
          <T v="caption" tone="faint" style={{ marginTop: 12 }}>
            Thresholds for alerts (low balance, small transactions) are under Profile.
          </T>
        </SheetBody>
      )}
    </Sheet>
  );
}
