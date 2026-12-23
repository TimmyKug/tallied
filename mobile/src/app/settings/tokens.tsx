import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as Clipboard from "expo-clipboard";
import { Stack } from "expo-router";
import { Bot, Copy, KeyRound, Plus } from "lucide-react-native";
import { useState } from "react";
import { Pressable, View } from "react-native";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, Divider, ErrorNote, Field, IconButton, Input, Row, Screen, Sheet, SheetBody, T } from "@/components/ui";
import { apiServer, del, get, post } from "@/lib/api";
import { confirm } from "@/lib/confirm";
import { timeAgo } from "@/lib/format";
import { useMeta } from "@/lib/queries";
import { alpha, fonts, useTheme } from "@/lib/theme";

type Token = { id: number; name: string; prefix: string; scopes: string[]; created_at: string; last_used_at: string | null };

export default function Tokens() {
  const { c } = useTheme();
  const tokens = useQuery({ queryKey: ["tokens"], queryFn: () => get<Token[]>("/auth/tokens") });
  const qc = useQueryClient();
  const [creating, setCreating] = useState(false);
  const revoke = useMutation({ mutationFn: (id: number) => del(`/auth/tokens/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["tokens"] }) });
  const cmd = `tallied mcp --url ${apiServer()} --token-file token.txt`;
  return (
    <>
      <Stack.Screen options={{ title: "", headerRight: () => <IconButton icon={Plus} label="New token" tone="accent" onPress={() => setCreating(true)} /> }} />
      <Screen title="API & assistants" subtitle="Tokens for scripts and AI assistants (MCP). Each token only gets the permissions you tick." onRefresh={() => Promise.all([tokens.refetch(), qc.invalidateQueries({ queryKey: ["assistants"] })])}>
        <ConnectedAssistants />
        <Card>
          {!tokens.data?.length && (
            <T v="small" tone="muted" style={{ padding: 18 }}>
              No tokens.
            </T>
          )}
          {tokens.data?.map((t, i) => (
            <View key={t.id}>
              {i > 0 && <Divider inset={56} />}
              <Row
                icon={KeyRound}
                title={
                  <T weight="medium" numberOfLines={1}>
                    {t.name}{" "}
                    <T v="caption" tone="faint" style={{ fontFamily: "monospace" }}>
                      {t.prefix}…
                    </T>
                  </T>
                }
                subtitle={`${t.scopes.join(", ")} · ${t.last_used_at ? `used ${timeAgo(t.last_used_at)}` : "never used"}`}
                trailing={
                  <Button
                    title="Revoke"
                    size="sm"
                    variant="ghost"
                    loading={revoke.isPending && revoke.variables === t.id}
                    onPress={async () => {
                      if (await confirm(`Revoke ${t.name}?`, t.name.startsWith("Tallied app") ? "If this is the phone you're holding, you'll be signed out." : undefined, "Revoke")) revoke.mutate(t.id);
                    }}
                  />
                }
              />
            </View>
          ))}
        </Card>
        <Card style={{ marginTop: 16, padding: 16, flexDirection: "row", gap: 14 }}>
          <Bot size={22} color={c.accent} />
          <View style={{ flex: 1, gap: 8 }}>
            <T v="small" tone="muted">
              Connect an assistant on your own computer with a token:
            </T>
            <Pressable onLongPress={() => Clipboard.setStringAsync(cmd)} style={{ backgroundColor: alpha(c.surface2, 1), borderRadius: 10, padding: 10 }}>
              <T v="caption" style={{ fontFamily: "monospace" }}>
                {cmd}
              </T>
            </Pressable>
            <T v="small" tone="muted">
              Give it <T v="small" style={{ ...fonts.semibold }}>read</T> to answer questions, plus <T v="small" style={{ ...fonts.semibold }}>write:annotations</T> to let it categorise and tag. It never overrides what you set by hand.
            </T>
          </View>
        </Card>
      </Screen>
      <NewToken open={creating} onClose={() => setCreating(false)} />
    </>
  );
}

type Assistants = {
  url: string | null;
  connected: { id: number; name: string; host: string; scopes: string[]; last_used_at: string | null }[];
};

/** Assistants that signed in through the MCP login (docs/mcp.md). Hidden while that is off. */
function ConnectedAssistants() {
  const qc = useQueryClient();
  const toast = useToast();
  const list = useQuery({ queryKey: ["assistants"], queryFn: () => get<Assistants>("/oauth/assistants"), retry: false });
  const disconnect = useMutation({ mutationFn: (id: number) => del(`/oauth/assistants/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["assistants"] }) });
  const url = list.data?.url;
  const connected = list.data?.connected ?? [];
  if (!url && !connected.length) return null;
  return (
    <Card style={{ marginBottom: 16 }}>
      {url && (
        <Row
          icon={Copy}
          title="Address for your assistant"
          subtitle={url}
          onPress={async () => {
            await Clipboard.setStringAsync(url);
            toast("Copied");
          }}
        />
      )}
      {!connected.length && (
        <T v="small" tone="muted" style={{ paddingHorizontal: 18, paddingBottom: 18 }}>
          Add it as a custom connector or MCP server, then sign in and choose what it may do. None connected yet.
        </T>
      )}
      {connected.map((a, i) => (
        <View key={a.id}>
          {(i > 0 || !!url) && <Divider inset={56} />}
          <Row
            icon={Bot}
            title={a.name}
            subtitle={`${a.host} · ${a.scopes.join(", ")} · ${a.last_used_at ? `used ${timeAgo(a.last_used_at)}` : "never used"}`}
            trailing={
              <Button
                title="Disconnect"
                size="sm"
                variant="ghost"
                loading={disconnect.isPending && disconnect.variables === a.id}
                onPress={async () => {
                  if (await confirm(`Disconnect ${a.name}?`, undefined, "Disconnect")) disconnect.mutate(a.id);
                }}
              />
            }
          />
        </View>
      ))}
      <ErrorNote error={disconnect.error} />
    </Card>
  );
}

function NewToken({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { c } = useTheme();
  const { data: meta } = useMeta();
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["read"]);
  const [created, setCreated] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () => post<{ token: string }>("/auth/tokens", { name: name.trim(), scopes }),
    onSuccess: (r) => {
      setCreated(r.token);
      qc.invalidateQueries({ queryKey: ["tokens"] });
    },
  });
  const close = () => {
    onClose();
    setCreated(null);
    setName("");
    setScopes(["read"]);
    create.reset();
  };
  return (
    <Sheet open={open} onClose={close} title={created ? "Your token" : "New token"} fill={!created}>
      <SheetBody>
        {created ? (
          <>
            <T v="small" tone="muted" style={{ marginBottom: 10 }}>
              Copy it now; it won't be shown again.
            </T>
            <View style={{ backgroundColor: c.surface2, borderRadius: 12, padding: 12, marginBottom: 12 }}>
              <T v="small" selectable style={{ fontFamily: "monospace" }}>
                {created}
              </T>
            </View>
            <Button
              title="Copy"
              icon={Copy}
              variant="primary"
              onPress={async () => {
                await Clipboard.setStringAsync(created);
                toast("Copied");
              }}
            />
            <Button title="Done" variant="ghost" style={{ marginTop: 8 }} onPress={close} />
          </>
        ) : (
          <>
            <Field label="Name">
              <Input value={name} onChangeText={setName} placeholder="My assistant" />
            </Field>
            <View style={{ gap: 8, marginBottom: 14 }}>
              {Object.entries(meta?.scopes ?? {}).map(([k, label]) => {
                const on = scopes.includes(k);
                return (
                  <Pressable
                    key={k}
                    onPress={() => setScopes(on ? scopes.filter((s) => s !== k) : [...scopes, k])}
                    style={{ flexDirection: "row", gap: 12, padding: 12, borderRadius: 14, borderWidth: 1, borderColor: on ? c.accent : c.border, backgroundColor: on ? c.accentSoft : c.card }}
                  >
                    <View style={{ width: 20, height: 20, borderRadius: 6, borderWidth: 1.5, borderColor: on ? c.accent : c.faint, backgroundColor: on ? c.accent : "transparent", marginTop: 1 }} />
                    <View style={{ flex: 1 }}>
                      <Badge tone={on ? "accent" : "neutral"}>{k}</Badge>
                      <T v="small" tone="muted" style={{ marginTop: 4 }}>
                        {label}
                      </T>
                    </View>
                  </Pressable>
                );
              })}
            </View>
            <ErrorNote error={create.error} />
            <Button title="Create token" variant="primary" size="lg" loading={create.isPending} disabled={!name.trim() || !scopes.length} onPress={() => create.mutate()} />
          </>
        )}
      </SheetBody>
    </Sheet>
  );
}
