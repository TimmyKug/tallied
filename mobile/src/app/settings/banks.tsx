import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Stack } from "expo-router";
import { Building2, CheckCircle2, Plus, RefreshCw, ShieldCheck, Smartphone, Trash2 } from "lucide-react-native";
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Image, Pressable, View } from "react-native";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, Divider, Empty, ErrorNote, Field, IconButton, Input, Screen, Select, Sheet, SheetBody, T } from "@/components/ui";
import { del, get, patch, post, put } from "@/lib/api";
import { confirm } from "@/lib/confirm";
import { timeAgo } from "@/lib/format";
import { isPhone, normalizePhone } from "@/lib/phone";
import { useLedgerRefresh, useMe, useMeta } from "@/lib/queries";
import { useTheme } from "@/lib/theme";

type Conn = {
  id: number;
  name: string;
  blz: string;
  server_url: string;
  login: string;
  has_pin: boolean;
  tan_mechanism: string | null;
  tan_medium: string | null;
  status: string;
  status_message: string | null;
  sca_valid_until: string | null;
  last_sync_at: string | null;
  last_success_at: string | null;
  account_map: Record<string, number | null>;
  enabled: boolean;
};
type Challenge = { status: "tan_required"; token: string; challenge: string; decoupled: boolean; image: string | null };
type SyncOk = {
  status: "ok";
  accounts: { name: string; imported: number; created: boolean; in_sync: boolean; bank_balance: string | null; holdings?: number }[];
  stats: { created: number };
};
type Mech = { id: string; name: string; decoupled: boolean };
type ProductStatus = { set: boolean; hint: string | null; length: number };

/** The 4th digit of a German bank code is the banking group; 6 and 9 are the cooperative banks,
 *  which nearly all share one FinTS server. */
function suggestUrl(blz: string): string | null {
  return /^\d{3}[69]\d{4}$/.test(blz) ? "https://fints1.atruvia.de/cgi-bin/hbciservlet" : null;
}

const STATUS: Record<string, [string, "pos" | "warn" | "neg" | "neutral"]> = {
  ok: ["connected", "pos"],
  tan_required: ["approval needed", "warn"],
  error: ["error", "neg"],
  new: ["not synced yet", "neutral"],
};

export default function Banks() {
  const { c } = useTheme();
  const { data: meta } = useMeta();
  const conns = useQuery({ queryKey: ["bank-connections"], queryFn: () => get<Conn[]>("/bank-connections") });
  const [adding, setAdding] = useState(false);
  const [syncing, setSyncing] = useState<Conn | null>(null);
  const toast = useToast();
  const remove = useMutation({
    mutationFn: (id: number) => del(`/bank-connections/${id}`),
    onSuccess: () => {
      conns.refetch();
      toast("Bank connection removed");
    },
    onError: (e) => toast((e as Error).message, { tone: "neg" }),
  });
  const [now] = useState(() => Date.now());
  const enabled = meta?.fints_enabled;

  return (
    <>
      <Stack.Screen options={{ title: "", headerRight: enabled ? () => <IconButton icon={Plus} label="Connect a bank" tone="accent" onPress={() => setAdding(true)} /> : undefined }} />
      <Screen title="Bank connections" subtitle="Read-only access over FinTS. Tallied can never move money." onRefresh={() => conns.refetch()}>
        {meta && !enabled ? (
          <Card>
            <Empty icon={Building2} title="Bank sync isn't set up yet">
              Automatic sync with German banks uses FinTS, which needs a free product registration from the Deutsche Kreditwirtschaft (see the FinTS guide in the docs). An admin enters its ID below. Until then, import statements by file.
            </Empty>
          </Card>
        ) : (
          <Card>
            {conns.data?.length === 0 && <Empty icon={Building2} title="No banks connected yet" action={<Button title="Connect a bank" variant="primary" icon={Plus} onPress={() => setAdding(true)} />} />}
            {conns.data?.map((b, i) => {
              const scaDays = b.sca_valid_until ? Math.round((new Date(b.sca_valid_until).getTime() - now) / 86400000) : null;
              const [label, tone] = STATUS[b.status] ?? [b.status, "neutral"];
              return (
                <View key={b.id}>
                  {i > 0 && <Divider inset={16} />}
                  <View style={{ padding: 16, gap: 10 }}>
                    <View style={{ flexDirection: "row", gap: 12, alignItems: "center" }}>
                      <View style={{ width: 40, height: 40, borderRadius: 12, backgroundColor: c.surface2, alignItems: "center", justifyContent: "center" }}>
                        <Building2 size={20} color={c.muted} />
                      </View>
                      <View style={{ flex: 1, minWidth: 0 }}>
                        <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                          <T weight="medium">{b.name}</T>
                          <Badge tone={tone}>{label}</Badge>
                        </View>
                        <T v="caption" tone="muted">
                          {b.last_success_at ? `Last sync ${timeAgo(b.last_success_at)}` : "Never synced"}
                          {scaDays !== null ? ` · approval ${scaDays > 0 ? `valid ${scaDays} more days` : "expired, renew now"}` : ""}
                        </T>
                      </View>
                    </View>
                    {b.status_message && (
                      <T v="caption" tone="neg">
                        {b.status_message}
                      </T>
                    )}
                    <View style={{ flexDirection: "row", gap: 8 }}>
                      <Button title="Sync now" icon={RefreshCw} size="sm" flex onPress={() => setSyncing(b)} />
                      <Button
                        title="Remove"
                        icon={Trash2}
                        size="sm"
                        variant="ghost"
                        loading={remove.isPending && remove.variables === b.id}
                        onPress={async () => {
                          if (await confirm(`Remove ${b.name}?`, "Its accounts and transactions stay.", "Remove")) remove.mutate(b.id);
                        }}
                      />
                    </View>
                  </View>
                </View>
              );
            })}
          </Card>
        )}
        <Card style={{ marginTop: 16, padding: 16, flexDirection: "row", gap: 14 }}>
          <ShieldCheck size={22} color={c.accent} />
          <T v="small" tone="muted" style={{ flex: 1 }}>
            Your PIN is encrypted on your server. Tallied only sends read requests (accounts, balances, statements); payment orders are blocked in code. Banks ask you to approve access in your banking app every 90 days or so; Tallied reminds you when that's due.
          </T>
        </Card>
        <ProductId />
        <Brokers />
      </Screen>
      <AddBank
        open={adding}
        onClose={() => setAdding(false)}
        onCreated={(b) => {
          setAdding(false);
          conns.refetch();
          setSyncing(b);
        }}
      />
      <SyncSheet
        conn={syncing}
        onClose={() => {
          setSyncing(null);
          conns.refetch();
        }}
      />
    </>
  );
}

/** The FinTS product registration ID, entered by an admin. */
function ProductId() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const st = useQuery({ queryKey: ["fints-product-id"], queryFn: () => get<ProductStatus>("/fints/product-id") });
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const save = useMutation({
    mutationFn: (product_id: string) => put<ProductStatus>("/fints/product-id", { product_id }),
    onSuccess: (data) => {
      qc.setQueryData(["fints-product-id"], data);
      qc.invalidateQueries({ queryKey: ["meta"] });
      setEditing(false);
      setValue("");
    },
  });
  const s = st.data;
  return (
    <Card style={{ marginTop: 16 }}>
      <CardHeader
        title="FinTS product ID"
        subtitle={s?.set ? `Set: ${s.length} characters, ending ${s.hint}. Compare with your registration letter.` : "Not set. Banks only talk to registered software; the registration is free."}
        action={me?.is_admin && !editing ? (s?.set ? "Change" : "Enter ID") : undefined}
        onAction={() => setEditing(true)}
      />
      {editing && (
        <View style={{ paddingHorizontal: 18, paddingBottom: 18 }}>
          <Field label="Registration ID" hint="Exactly as in the registration email or letter; spaces are ignored. It's stored encrypted and never shown again.">
            <Input autoFocus autoCapitalize="characters" autoCorrect={false} value={value} onChangeText={setValue} style={{ fontFamily: "monospace" }} />
          </Field>
          <ErrorNote error={save.error} />
          <View style={{ flexDirection: "row", gap: 8 }}>
            <Button title="Save" variant="primary" flex loading={save.isPending} disabled={!value.trim()} onPress={() => save.mutate(value)} />
            <Button
              title="Cancel"
              variant="ghost"
              onPress={() => {
                setEditing(false);
                save.reset();
              }}
            />
            {s?.set && <Button title="Remove" variant="ghost" onPress={() => save.mutate("")} />}
          </View>
        </View>
      )}
    </Card>
  );
}

function AddBank({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (c: Conn) => void }) {
  const { c } = useTheme();
  const blank = { name: "", blz: "", server_url: "", login: "", customer_id: "", pin: "" };
  const [step, setStep] = useState<"login" | "mechanism">("login");
  const [f, setF] = useState(blank);
  const [conn, setConn] = useState<Conn | null>(null);
  const [mechs, setMechs] = useState<Mech[]>([]);
  const [mech, setMech] = useState("");
  const [media, setMedia] = useState<string[]>([]);
  const [medium, setMedium] = useState("");
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setStep("login");
      setConn(null);
      setMedia([]);
      setMedium("");
      setF(blank);
    }
  }
  const create = useMutation({
    mutationFn: async () => {
      const b = await post<Conn>("/bank-connections", { ...f, customer_id: f.customer_id || null });
      let m: Mech[];
      try {
        m = await get<Mech[]>(`/bank-connections/${b.id}/tan-mechanisms`);
      } catch (e) {
        // The bank refused (wrong login, product not registered…): don't leave a broken connection behind.
        await del(`/bank-connections/${b.id}`).catch(() => undefined);
        throw e;
      }
      setConn(b);
      setMechs(m);
      setMech(m.find((x) => x.decoupled)?.id ?? m[0]?.id ?? "");
      setStep("mechanism");
    },
  });
  const choose = useMutation({
    mutationFn: async () => {
      if (!conn) return;
      let b = await patch<Conn>(`/bank-connections/${conn.id}`, { tan_mechanism: mech, ...(medium ? { tan_medium: medium } : {}) });
      if (!medium) {
        const m = await get<string[]>(`/bank-connections/${conn.id}/tan-media`);
        if (m.length > 1) {
          setMedia(m);
          setMedium(m[0]);
          return;
        }
        if (m.length === 1) b = await patch<Conn>(`/bank-connections/${conn.id}`, { tan_medium: m[0] });
      }
      onCreated(b);
    },
  });
  const set = (k: keyof typeof f) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  const suggestion = suggestUrl(f.blz);
  return (
    <Sheet open={open} onClose={onClose} title="Connect a bank" fill>
      <SheetBody>
        {step === "login" ? (
          <>
            <Field label="Name">
              <Input value={f.name} onChangeText={set("name")} placeholder="My bank" />
            </Field>
            <Field label="Bank code (BLZ)">
              <Input value={f.blz} onChangeText={(v) => set("blz")(v.replace(/\D/g, "").slice(0, 8))} keyboardType="number-pad" placeholder="8 digits" />
            </Field>
            <Field
              label="FinTS server URL"
              hint={
                suggestion && f.server_url !== suggestion ? (
                  <T v="caption" tone="muted">
                    Volksbanks and Raiffeisenbanks almost all use{" "}
                    <T v="caption" tone="accent" onPress={() => set("server_url")(suggestion)}>
                      {suggestion}
                    </T>
                    . Tap to use it.
                  </T>
                ) : (
                  "Your bank publishes it, usually under “HBCI/FinTS” in its online-banking help."
                )
              }
            >
              <Input value={f.server_url} onChangeText={set("server_url")} autoCapitalize="none" autoCorrect={false} keyboardType="url" placeholder="https://…" />
            </Field>
            <Field label="Login name / user ID">
              <Input value={f.login} onChangeText={set("login")} autoCapitalize="none" autoCorrect={false} autoComplete="username" />
            </Field>
            <Field label="Customer ID" hint="Only if your bank uses a separate one.">
              <Input value={f.customer_id} onChangeText={set("customer_id")} autoCapitalize="none" autoCorrect={false} />
            </Field>
            <Field label="Online-banking PIN">
              <Input value={f.pin} onChangeText={set("pin")} secureTextEntry autoComplete="current-password" />
            </Field>
            <ErrorNote error={create.error} />
            <Button title="Continue" variant="primary" size="lg" loading={create.isPending} disabled={!f.name || f.blz.length !== 8 || !f.server_url || !f.login || !f.pin} onPress={() => create.mutate()} />
          </>
        ) : (
          <>
            <T v="small" tone="muted" style={{ marginBottom: 12 }}>
              How do you approve banking requests?
            </T>
            <View style={{ gap: 8, marginBottom: 14 }}>
              {mechs.map((m) => {
                const on = mech === m.id;
                return (
                  <Pressable
                    key={m.id}
                    onPress={() => setMech(m.id)}
                    style={{ flexDirection: "row", alignItems: "center", gap: 12, padding: 14, borderRadius: 16, borderWidth: 1, borderColor: on ? c.accent : c.border, backgroundColor: on ? c.accentSoft : c.card }}
                  >
                    <Smartphone size={18} color={on ? c.accent : c.muted} />
                    <T style={{ flex: 1 }}>{m.name}</T>
                    {m.decoupled && <Badge tone="accent">in app</Badge>}
                  </Pressable>
                );
              })}
            </View>
            {media.length > 1 && (
              <Field label="Device">
                <Select value={medium} options={media.map((m) => ({ value: m, label: m }))} onChange={(v) => v && setMedium(v)} title="TAN device" />
              </Field>
            )}
            <ErrorNote error={choose.error} />
            <Button title="Continue to first sync" variant="primary" size="lg" loading={choose.isPending} disabled={!mech} onPress={() => choose.mutate()} />
          </>
        )}
      </SheetBody>
    </Sheet>
  );
}

type SyncState = { phase: "idle" | "running" | "tan" | "done" | "error"; challenge?: Challenge; result?: SyncOk; error?: unknown };

function SyncSheet({ conn, onClose }: { conn: Conn | null; onClose: () => void }) {
  const { c } = useTheme();
  const [state, setState] = useState<SyncState>({ phase: "idle" });
  const [tan, setTan] = useState("");
  const [history, setHistory] = useState("");
  const [shown, setShown] = useState(conn);
  const poll = useRef<ReturnType<typeof setTimeout> | null>(null);
  const alive = useRef(true);
  const refresh = useLedgerRefresh();
  const stop = () => {
    if (poll.current) clearTimeout(poll.current);
    poll.current = null;
  };
  if (conn !== shown) {
    setShown(conn);
    setState({ phase: "idle" });
    setTan("");
  }
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      stop();
    };
  }, []);

  const handle = (r: Challenge | SyncOk) => {
    if (!alive.current) return;
    if (r.status === "ok") {
      stop();
      refresh();
      setState({ phase: "done", result: r });
    } else {
      setState({ phase: "tan", challenge: r });
      // Decoupled (app) approval: ask again every few seconds until the bank says yes.
      if (r.decoupled) poll.current = setTimeout(() => send(r.token, ""), 3000);
    }
  };
  const fail = (e: unknown) => {
    stop();
    if (alive.current) setState({ phase: "error", error: e });
  };
  const start = () => {
    if (!conn) return;
    setState({ phase: "running" });
    post<Challenge | SyncOk>(`/bank-connections/${conn.id}/sync`, history ? { history_days: Number(history) } : {}).then(handle, fail);
  };
  const send = (token: string, value: string) => {
    if (!conn) return;
    post<Challenge | SyncOk>(`/bank-connections/${conn.id}/tan`, { token, tan: value }).then(handle, fail);
  };
  const close = () => {
    stop();
    if (state.phase === "tan" && conn) del(`/bank-connections/${conn.id}/tan`).catch(() => {});
    onClose();
  };

  return (
    <Sheet open={!!conn} onClose={close} title={conn ? `Sync ${conn.name}` : "Sync"}>
      <SheetBody>
        {state.phase === "idle" && (
          <>
            <T v="small" tone="muted" style={{ marginBottom: 14 }}>
              Tallied fetches new transactions since the last sync{conn?.last_success_at ? "" : " (the first time: as much history as your bank provides)"}.
            </T>
            <Field label="Fetch history" hint="Older history may need an extra approval.">
              <Select
                value={history}
                onChange={(v) => setHistory(v ?? "")}
                title="Fetch history"
                options={[
                  { value: "", label: "Since last sync" },
                  { value: "90", label: "Last 90 days" },
                  { value: "365", label: "Last year" },
                  { value: "3650", label: "Everything available" },
                ]}
              />
            </Field>
            <Button title="Start sync" variant="primary" size="lg" icon={RefreshCw} onPress={start} />
          </>
        )}
        {state.phase === "running" && (
          <View style={{ alignItems: "center", paddingVertical: 36, gap: 14 }}>
            <ActivityIndicator size="large" color={c.accent} />
            <T tone="muted">Talking to your bank…</T>
          </View>
        )}
        {state.phase === "tan" && state.challenge && (
          <View style={{ alignItems: "center", gap: 14, paddingVertical: 8 }}>
            <Smartphone size={40} color={c.accent} />
            <T style={{ textAlign: "center" }}>{state.challenge.challenge}</T>
            {state.challenge.image && <Image source={{ uri: state.challenge.image }} style={{ width: 220, height: 220, borderRadius: 12, backgroundColor: "#fff" }} resizeMode="contain" accessibilityLabel="TAN challenge" />}
            {state.challenge.decoupled ? (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <ActivityIndicator size="small" color={c.muted} />
                <T v="small" tone="muted">
                  Waiting for your approval in the banking app…
                </T>
              </View>
            ) : (
              <View style={{ flexDirection: "row", gap: 8, alignSelf: "stretch" }}>
                <View style={{ flex: 1 }}>
                  <Input autoFocus keyboardType="number-pad" autoComplete="one-time-code" textContentType="oneTimeCode" value={tan} onChangeText={setTan} placeholder="TAN" />
                </View>
                <Button
                  title="Send"
                  variant="primary"
                  disabled={!tan}
                  onPress={() => {
                    const ch = state.challenge;
                    if (!ch) return;
                    setState((s) => ({ ...s, phase: "running" }));
                    send(ch.token, tan);
                    setTan("");
                  }}
                />
              </View>
            )}
          </View>
        )}
        {state.phase === "done" && state.result && (
          <>
            <View style={{ alignItems: "center", marginBottom: 14 }}>
              <CheckCircle2 size={40} color={c.accent} />
              <T v="heading" style={{ marginTop: 8 }}>
                {state.result.stats.created} new transaction{state.result.stats.created === 1 ? "" : "s"}
              </T>
            </View>
            <Card style={{ marginBottom: 14 }}>
              {state.result.accounts.map((a, i) => (
                <View key={a.name}>
                  {i > 0 && <Divider inset={16} />}
                  <View style={{ flexDirection: "row", alignItems: "center", padding: 14, gap: 8 }}>
                    <T style={{ flex: 1 }} numberOfLines={1}>
                      {a.name}
                    </T>
                    {a.created && <Badge tone="accent">new</Badge>}
                    <T v="caption" tone={a.in_sync ? "muted" : "warn"}>
                      {a.imported} new · {a.in_sync ? "balance matches" : "balance differs"}
                    </T>
                  </View>
                </View>
              ))}
            </Card>
            <Button title="Done" variant="primary" onPress={close} />
          </>
        )}
        {state.phase === "error" && (
          <>
            <ErrorNote error={state.error} />
            <Button title="Try again" onPress={() => setState({ phase: "idle" })} />
          </>
        )}
      </SheetBody>
    </Sheet>
  );
}

// --- Trade Republic (through pytr) ------------------------------------------------------------

type Broker = {
  id: number;
  kind: string;
  name: string;
  phone_hint: string;
  has_session: boolean;
  status: string;
  status_message: string | null;
  last_sync_at: string | null;
  last_success_at: string | null;
  enabled: boolean;
};
type BrokerLogin = { status: "login_required"; token: string; needs_code: boolean; challenge: string };

const BROKER_STATUS: Record<string, [string, "pos" | "warn" | "neg" | "neutral"]> = {
  ok: ["connected", "pos"],
  login_required: ["login needed", "warn"],
  error: ["error", "neg"],
  new: ["not synced yet", "neutral"],
};

function Brokers() {
  const { c } = useTheme();
  const available = useQuery({ queryKey: ["broker-available"], queryFn: () => get<{ traderepublic: boolean }>("/broker-connections/available") });
  const brokers = useQuery({ queryKey: ["broker-connections"], queryFn: () => get<Broker[]>("/broker-connections") });
  const [adding, setAdding] = useState(false);
  const [syncing, setSyncing] = useState<Broker | null>(null);
  const toast = useToast();
  const remove = useMutation({
    mutationFn: (id: number) => del(`/broker-connections/${id}`),
    onSuccess: () => {
      brokers.refetch();
      toast("Connection removed");
    },
    onError: (e) => toast((e as Error).message, { tone: "neg" }),
  });
  if (available.data && !available.data.traderepublic && !brokers.data?.length) {
    return (
      <Card style={{ marginTop: 16, padding: 16 }}>
        <T v="small" tone="muted">
          Trade Republic sync isn't installed on your server. It's optional: see the Trade Republic guide in the docs.
        </T>
      </Card>
    );
  }
  return (
    <>
      <Card style={{ marginTop: 16 }}>
        <CardHeader
          title="Trade Republic"
          subtitle="Through pytr, an unofficial client. Read-only: orders, savings plans and payouts are blocked in code."
          action={available.data?.traderepublic ? "Connect" : undefined}
          onAction={() => setAdding(true)}
        />
        {brokers.data?.length === 0 && (
          <T v="small" tone="muted" style={{ paddingHorizontal: 18, paddingBottom: 14 }}>
            Not connected.
          </T>
        )}
        {brokers.data?.map((b) => {
          const [label, tone] = BROKER_STATUS[b.status] ?? [b.status, "neutral"];
          return (
            <View key={b.id}>
              <Divider inset={16} />
              <View style={{ padding: 16, gap: 10 }}>
                <View style={{ flexDirection: "row", gap: 12, alignItems: "center" }}>
                  <View style={{ width: 40, height: 40, borderRadius: 12, backgroundColor: c.surface2, alignItems: "center", justifyContent: "center" }}>
                    <Smartphone size={20} color={c.muted} />
                  </View>
                  <View style={{ flex: 1, minWidth: 0 }}>
                    <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <T weight="medium">{b.name}</T>
                      <Badge tone={tone}>{label}</Badge>
                    </View>
                    <T v="caption" tone="muted">
                      {b.phone_hint} · {b.last_success_at ? `Last sync ${timeAgo(b.last_success_at)}` : "Never synced"}
                    </T>
                  </View>
                </View>
                {b.status_message && (
                  <T v="caption" tone="neg">
                    {b.status_message}
                  </T>
                )}
                <View style={{ flexDirection: "row", gap: 8 }}>
                  <Button title={b.status === "login_required" ? "Log in and sync" : "Sync now"} icon={RefreshCw} size="sm" flex onPress={() => setSyncing(b)} />
                  <Button
                    title="Remove"
                    icon={Trash2}
                    size="sm"
                    variant="ghost"
                    loading={remove.isPending && remove.variables === b.id}
                    onPress={async () => {
                      if (await confirm(`Remove ${b.name}?`, "Its accounts and transactions stay.", "Remove")) remove.mutate(b.id);
                    }}
                  />
                </View>
              </View>
            </View>
          );
        })}
        <T v="caption" tone="muted" style={{ paddingHorizontal: 18, paddingBottom: 16 }}>
          Buys, sells and savings plans are transfers to a depot account, so investing never counts as income or spending. Logging in keeps your phone logged in to Trade Republic.
        </T>
      </Card>
      <AddBroker
        open={adding}
        onClose={() => setAdding(false)}
        onCreated={(b) => {
          setAdding(false);
          brokers.refetch();
          setSyncing(b);
        }}
      />
      <BrokerSyncSheet
        conn={syncing}
        onClose={() => {
          setSyncing(null);
          brokers.refetch();
        }}
      />
    </>
  );
}

function AddBroker({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (b: Broker) => void }) {
  const blank = { name: "Trade Republic", phone: "", pin: "" };
  const [f, setF] = useState(blank);
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) setF(blank);
  }
  const create = useMutation({
    mutationFn: () => post<Broker>("/broker-connections", { name: f.name, phone: normalizePhone(f.phone), pin: f.pin }),
    onSuccess: onCreated,
  });
  const set = (k: keyof typeof f) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  return (
    <Sheet open={open} onClose={onClose} title="Connect Trade Republic" fill>
      <SheetBody>
        <T v="small" tone="muted" style={{ marginBottom: 14 }}>
          Tallied logs in like Trade Republic's web app, through the open-source client pytr. Trade Republic doesn't offer this officially, so it can stop working when they change something.
        </T>
        <Field label="Name">
          <Input value={f.name} onChangeText={set("name")} />
        </Field>
        <Field label="Phone number" hint="The one you log in with, e.g. +49 151 23456789.">
          <Input value={f.phone} onChangeText={set("phone")} keyboardType="phone-pad" autoComplete="tel" textContentType="telephoneNumber" placeholder="+49…" />
        </Field>
        <Field label="PIN" hint="Your 4-digit Trade Republic PIN. Stored encrypted on your server.">
          <Input value={f.pin} onChangeText={(v) => set("pin")(v.replace(/\D/g, "").slice(0, 4))} keyboardType="number-pad" secureTextEntry autoComplete="current-password" />
        </Field>
        <ErrorNote error={create.error} />
        <Button
          title="Continue to login"
          variant="primary"
          size="lg"
          loading={create.isPending}
          disabled={!f.name || !isPhone(f.phone) || f.pin.length !== 4}
          onPress={() => create.mutate()}
        />
      </SheetBody>
    </Sheet>
  );
}

type BrokerSyncState = { phase: "idle" | "running" | "login" | "done" | "error"; login?: BrokerLogin; result?: SyncOk; error?: unknown };

function BrokerSyncSheet({ conn, onClose }: { conn: Broker | null; onClose: () => void }) {
  const { c } = useTheme();
  const [state, setState] = useState<BrokerSyncState>({ phase: "idle" });
  const [code, setCode] = useState("");
  const [history, setHistory] = useState("");
  const [shown, setShown] = useState(conn);
  const poll = useRef<ReturnType<typeof setTimeout> | null>(null);
  const alive = useRef(true);
  const refresh = useLedgerRefresh();
  const stop = () => {
    if (poll.current) clearTimeout(poll.current);
    poll.current = null;
  };
  if (conn !== shown) {
    setShown(conn);
    setState({ phase: "idle" });
    setCode("");
    setHistory("");
  }
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      stop();
    };
  }, []);

  const handle = (r: BrokerLogin | SyncOk) => {
    if (!alive.current) return;
    if (r.status === "ok") {
      stop();
      refresh();
      setState({ phase: "done", result: r });
    } else {
      setState({ phase: "login", login: r });
      // Confirmation in the Trade Republic app: ask again every few seconds until it's given.
      if (!r.needs_code) poll.current = setTimeout(() => send(r.token, ""), 3000);
    }
  };
  const fail = (e: unknown) => {
    stop();
    if (alive.current) setState({ phase: "error", error: e });
  };
  const start = () => {
    if (!conn) return;
    setState({ phase: "running" });
    post<BrokerLogin | SyncOk>(`/broker-connections/${conn.id}/sync`, history ? { history_days: Number(history) } : {}).then(handle, fail);
  };
  const send = (token: string, value: string) => {
    if (!conn) return;
    post<BrokerLogin | SyncOk>(`/broker-connections/${conn.id}/login`, { token, code: value }).then(handle, fail);
  };
  const close = () => {
    stop();
    if (state.phase === "login" && conn) del(`/broker-connections/${conn.id}/login`).catch(() => {});
    onClose();
  };

  return (
    <Sheet open={!!conn} onClose={close} title={conn ? `Sync ${conn.name}` : "Sync"}>
      <SheetBody>
        {state.phase === "idle" && (
          <>
            <T v="small" tone="muted" style={{ marginBottom: 14 }}>
              Tallied reads your timeline since the last sync{conn?.last_success_at ? "" : " (the first time: all of it)"} and your depot's current positions.
            </T>
            {conn?.last_success_at && (
              <Field label="Read again">
                <Select
                  value={history}
                  onChange={(v) => setHistory(v ?? "")}
                  title="Read again"
                  options={[
                    { value: "", label: "Since last sync" },
                    { value: "90", label: "Last 90 days" },
                    { value: "3650", label: "Everything" },
                  ]}
                />
              </Field>
            )}
            <Button title="Start sync" variant="primary" size="lg" icon={RefreshCw} onPress={start} />
          </>
        )}
        {state.phase === "running" && (
          <View style={{ alignItems: "center", paddingVertical: 36, gap: 14 }}>
            <ActivityIndicator size="large" color={c.accent} />
            <T tone="muted" style={{ textAlign: "center" }}>
              Reading from Trade Republic… the first time can take a few minutes.
            </T>
          </View>
        )}
        {state.phase === "login" && state.login && (
          <View style={{ alignItems: "center", gap: 14, paddingVertical: 8 }}>
            <Smartphone size={40} color={c.accent} />
            <T style={{ textAlign: "center" }}>{state.login.challenge}</T>
            {state.login.needs_code ? (
              <View style={{ flexDirection: "row", gap: 8, alignSelf: "stretch" }}>
                <View style={{ flex: 1 }}>
                  <Input autoFocus keyboardType="number-pad" autoComplete="one-time-code" textContentType="oneTimeCode" value={code} onChangeText={setCode} placeholder="Code" />
                </View>
                <Button
                  title="Send"
                  variant="primary"
                  disabled={!code}
                  onPress={() => {
                    const login = state.login;
                    if (!login) return;
                    setState((s) => ({ ...s, phase: "running" }));
                    send(login.token, code);
                    setCode("");
                  }}
                />
              </View>
            ) : (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                <ActivityIndicator size="small" color={c.muted} />
                <T v="small" tone="muted">
                  Waiting for your confirmation in the Trade Republic app…
                </T>
              </View>
            )}
          </View>
        )}
        {state.phase === "done" && state.result && (
          <>
            <View style={{ alignItems: "center", marginBottom: 14 }}>
              <CheckCircle2 size={40} color={c.accent} />
              <T v="heading" style={{ marginTop: 8 }}>
                {state.result.stats.created ?? 0} new transaction{state.result.stats.created === 1 ? "" : "s"}
              </T>
            </View>
            <Card style={{ marginBottom: 14 }}>
              {state.result.accounts.map((a, i) => (
                <View key={a.name}>
                  {i > 0 && <Divider inset={16} />}
                  <View style={{ flexDirection: "row", alignItems: "center", padding: 14, gap: 8 }}>
                    <T style={{ flex: 1 }} numberOfLines={1}>
                      {a.name}
                    </T>
                    {a.created && <Badge tone="accent">new</Badge>}
                    <T v="caption" tone={a.in_sync ? "muted" : "warn"}>
                      {a.holdings !== undefined ? `${a.holdings} positions` : `${a.imported} new · ${a.in_sync ? "balance matches" : "balance differs"}`}
                    </T>
                  </View>
                </View>
              ))}
            </Card>
            <Button title="Done" variant="primary" onPress={close} />
          </>
        )}
        {state.phase === "error" && (
          <>
            <ErrorNote error={state.error} />
            <Button title="Try again" onPress={() => setState({ phase: "idle" })} />
          </>
        )}
      </SheetBody>
    </Sheet>
  );
}
