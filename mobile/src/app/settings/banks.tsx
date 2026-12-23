import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Stack, useLocalSearchParams } from "expo-router";
import * as Clipboard from "expo-clipboard";
import * as DocumentPicker from "expo-document-picker";
import { File } from "expo-file-system";
import { Image } from "expo-image";
import * as WebBrowser from "expo-web-browser";
import { type LucideIcon, ArrowLeft, Building2, CheckCircle2, ChevronRight, Copy, ExternalLink, FileKey, Landmark, Plus, RefreshCw, ShieldCheck, Smartphone, Trash2, TrendingUp } from "lucide-react-native";
import { type ReactNode, memo, useEffect, useMemo, useRef, useState } from "react";
import { ActivityIndicator, FlatList, Linking, Platform, Pressable, View } from "react-native";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, Divider, Empty, ErrorNote, Field, IconButton, Input, Screen, SearchInput, Segmented, Select, Sheet, SheetBody, T, ripple } from "@/components/ui";
import { del, get, patch, post, put } from "@/lib/api";
import { confirm } from "@/lib/confirm";
import { timeAgo } from "@/lib/format";
import { BANK_RETURN_URL, type BankReturn, bankReturn, bankReturnFromUrl, firstTime, foldName, smallLogo } from "@/lib/openbanking";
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
  auth_required: ["approval needed", "warn"],
  login_required: ["login needed", "warn"],
  error: ["error", "neg"],
  new: ["not synced yet", "neutral"],
};

type Methods = { fints: boolean; ob: boolean; tr: boolean };
type ConnRowData = { key: string; name: string; icon: LucideIcon; via: string; status: string; detail: string; message: string | null; actions: ReactNode };

/** Every connection in one list, however it talks to the bank, and one way to add one: the plus
 *  button. Which method a bank uses only shows up as a small label. */
export default function Banks() {
  const { c } = useTheme();
  const { data: me } = useMe();
  const { data: meta } = useMeta();
  const fints = useQuery({ queryKey: ["bank-connections"], queryFn: () => get<Conn[]>("/bank-connections"), enabled: !!meta?.fints_enabled });
  const brokers = useQuery({ queryKey: ["broker-connections"], queryFn: () => get<Broker[]>("/broker-connections") });
  const trAvailable = useQuery({ queryKey: ["broker-available"], queryFn: () => get<{ traderepublic: boolean }>("/broker-connections/available") });
  const obApp = useQuery({ queryKey: ["open-banking-app"], queryFn: () => get<ObApp>("/open-banking/app"), staleTime: 60_000 });
  const obConns = useQuery({ queryKey: ["open-banking-connections"], queryFn: () => get<ObConn[]>("/open-banking/connections") });
  const [adding, setAdding] = useState(false);
  const [syncFints, setSyncFints] = useState<Conn | null>(null);
  const [syncBroker, setSyncBroker] = useState<Broker | null>(null);
  const [syncOb, setSyncOb] = useState<{ conn: ObConn; auto: boolean } | null>(null);
  const [now] = useState(() => Date.now());
  const params = useLocalSearchParams();
  const toast = useToast();

  const methods: Methods = { fints: !!meta?.fints_enabled, ob: !!obApp.data?.set && !!obApp.data.libraries, tr: !!trAvailable.data?.traderepublic };
  const refetchAll = () => Promise.all([meta?.fints_enabled ? fints.refetch() : null, brokers.refetch(), obConns.refetch(), obApp.refetch()]);

  // Back from the bank's approval page (the in-app browser's result, or the deep link when the
  // bank's app handed back to the system browser).
  const handleReturn = async (r: BankReturn | null) => {
    if (!r || !firstTime(r)) return;
    if (r.error) toast(r.error, { tone: "neg" });
    const fresh = await obConns.refetch();
    const conn = r.connected ? fresh.data?.find((x) => x.id === r.id) : undefined;
    if (conn) setSyncOb({ conn, auto: true });
  };
  useEffect(() => {
    void Promise.resolve(bankReturn(params)).then(handleReturn);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.open_banking, params.open_banking_connected, params.open_banking_error]);
  const approve = async (url: string) => {
    const r = await WebBrowser.openAuthSessionAsync(url, BANK_RETURN_URL);
    if (r.type === "success") await handleReturn(bankReturnFromUrl(r.url));
    else obConns.refetch();
  };

  const removeOpts = (path: string, refetch: () => unknown) => ({
    mutationFn: (id: number) => del(`${path}/${id}`),
    onSuccess: () => {
      refetch();
      toast("Connection removed");
    },
    onError: (e: unknown) => toast((e as Error).message, { tone: "neg" }),
  });
  const removeFints = useMutation(removeOpts("/bank-connections", fints.refetch));
  const removeBroker = useMutation(removeOpts("/broker-connections", brokers.refetch));
  const removeOb = useMutation(removeOpts("/open-banking/connections", obConns.refetch));
  const renew = useMutation({
    mutationFn: (id: number) => post<{ url: string }>(`/open-banking/connections/${id}/authorize`, { app: true }),
    onSuccess: (r) => approve(r.url),
    onError: (e) => toast((e as Error).message, { tone: "neg" }),
  });

  const removeButton = (name: string, pending: boolean, onRemove: () => void, extra = "") => (
    <Button
      title="Remove"
      icon={Trash2}
      size="sm"
      variant="ghost"
      loading={pending}
      onPress={async () => {
        if (await confirm(`Remove ${name}?`, `${extra}Its accounts and transactions stay.`, "Remove")) onRemove();
      }}
    />
  );
  const lastSync = (at: string | null) => (at ? `Last sync ${timeAgo(at)}` : "Never synced");
  const daysLeft = (until: string | null) => (until ? Math.round((new Date(until).getTime() - now) / 86400000) : null);
  const valid = (d: number | null) => (d === null ? "" : ` · approval ${d > 0 ? `valid ${d} more days` : "ended, renew now"}`);

  const rows: ConnRowData[] = [];
  for (const b of fints.data ?? []) {
    rows.push({
      key: `fints-${b.id}`,
      name: b.name,
      icon: Building2,
      via: "FinTS",
      status: b.status,
      detail: `${lastSync(b.last_success_at)}${valid(daysLeft(b.sca_valid_until))}`,
      message: b.status_message,
      actions: (
        <>
          <Button title="Sync now" icon={RefreshCw} size="sm" flex onPress={() => setSyncFints(b)} />
          {removeButton(b.name, removeFints.isPending && removeFints.variables === b.id, () => removeFints.mutate(b.id))}
        </>
      ),
    });
  }
  for (const b of obConns.data ?? []) {
    const d = daysLeft(b.valid_until);
    const needsApproval = b.status === "auth_required" || !b.has_session || (d !== null && d <= 14);
    rows.push({
      key: `ob-${b.id}`,
      name: b.name,
      icon: Landmark,
      via: "Enable Banking",
      status: b.status,
      detail: `${b.accounts.filter((x) => !x.ignored).length} accounts · ${lastSync(b.last_success_at)}${b.has_session ? valid(d) : ""}`,
      message: b.status_message,
      actions: (
        <>
          {needsApproval && methods.ob && (
            <Button title={b.has_session ? "Renew" : "Approve"} icon={ExternalLink} size="sm" variant="primary" flex loading={renew.isPending && renew.variables === b.id} onPress={() => renew.mutate(b.id)} />
          )}
          {b.has_session && b.status !== "auth_required" && (
            <Button title={needsApproval && methods.ob ? "Sync" : "Sync now"} icon={RefreshCw} size="sm" flex disabled={!methods.ob} onPress={() => setSyncOb({ conn: b, auto: false })} />
          )}
          {removeButton(b.name, removeOb.isPending && removeOb.variables === b.id, () => removeOb.mutate(b.id), "Access at the bank ends. ")}
        </>
      ),
    });
  }
  for (const b of brokers.data ?? []) {
    rows.push({
      key: `tr-${b.id}`,
      name: b.name,
      icon: TrendingUp,
      via: "pytr",
      status: b.status,
      detail: `${b.phone_hint} · ${lastSync(b.last_success_at)}`,
      message: b.status_message,
      actions: (
        <>
          <Button title={b.status === "login_required" ? "Log in and sync" : "Sync now"} icon={RefreshCw} size="sm" flex onPress={() => setSyncBroker(b)} />
          {removeButton(b.name, removeBroker.isPending && removeBroker.variables === b.id, () => removeBroker.mutate(b.id))}
        </>
      ),
    });
  }
  rows.sort((a, b) => a.name.localeCompare(b.name));
  const loading = (methods.fints && fints.isLoading) || obConns.isLoading || brokers.isLoading;

  return (
    <>
      <Stack.Screen options={{ title: "", headerRight: () => <IconButton icon={Plus} label="Add a bank" tone="accent" onPress={() => setAdding(true)} /> }} />
      <Screen title="Bank connections" subtitle="Banks, cards and brokers, all read-only. Tallied can never move money." onRefresh={refetchAll}>
        <Card>
          {loading ? (
            <View style={{ padding: 24 }}>
              <ActivityIndicator />
            </View>
          ) : rows.length === 0 ? (
            <Empty icon={Building2} title="No banks connected yet" action={<Button title="Add a bank" variant="primary" icon={Plus} onPress={() => setAdding(true)} />}>
              Pick your bank, log in once, and Tallied keeps balances and transactions up to date.
            </Empty>
          ) : (
            rows.map((r, i) => {
              const [label, tone] = STATUS[r.status] ?? [r.status, "neutral"];
              return (
                <View key={r.key}>
                  {i > 0 && <Divider inset={16} />}
                  <View style={{ padding: 16, gap: 10 }}>
                    <View style={{ flexDirection: "row", gap: 12, alignItems: "center" }}>
                      <View style={{ width: 40, height: 40, borderRadius: 12, backgroundColor: c.surface2, alignItems: "center", justifyContent: "center" }}>
                        <r.icon size={20} color={c.muted} />
                      </View>
                      <View style={{ flex: 1, minWidth: 0 }}>
                        <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                          <T weight="medium">{r.name}</T>
                          <Badge tone={tone}>{label}</Badge>
                        </View>
                        <T v="caption" tone="muted">
                          <T v="caption" tone="faint">
                            {r.via}
                          </T>
                          {` · ${r.detail}`}
                        </T>
                      </View>
                    </View>
                    {r.message && (
                      <T v="caption" tone="neg">
                        {r.message}
                      </T>
                    )}
                    <View style={{ flexDirection: "row", gap: 8 }}>{r.actions}</View>
                  </View>
                </View>
              );
            })
          )}
        </Card>
        <Card style={{ marginTop: 16, padding: 16, flexDirection: "row", gap: 14 }}>
          <ShieldCheck size={22} color={c.accent} />
          <T v="small" tone="muted" style={{ flex: 1 }}>
            Tallied only reads accounts, balances and transactions; payments, orders and transfers are blocked in code. PINs and logins are stored encrypted on your server. Banks ask you to approve access again every 90 to 180 days;
            Tallied reminds you when that's due.
          </T>
        </Card>
        {me?.is_admin && <MethodsCard app={obApp.data} trInstalled={methods.tr} />}
      </Screen>
      <AddConnection
        open={adding}
        methods={methods}
        isAdmin={!!me?.is_admin}
        onClose={() => setAdding(false)}
        onFints={(b) => {
          setAdding(false);
          fints.refetch();
          setSyncFints(b);
        }}
        onBroker={(b) => {
          setAdding(false);
          brokers.refetch();
          setSyncBroker(b);
        }}
        onBankUrl={(url) => {
          setAdding(false);
          void approve(url);
        }}
      />
      <SyncSheet
        conn={syncFints}
        onClose={() => {
          setSyncFints(null);
          fints.refetch();
        }}
      />
      <BrokerSyncSheet
        conn={syncBroker}
        onClose={() => {
          setSyncBroker(null);
          brokers.refetch();
        }}
      />
      <ObSyncSheet
        conn={syncOb?.conn ?? null}
        auto={!!syncOb?.auto}
        onClose={() => {
          setSyncOb(null);
          obConns.refetch();
        }}
      />
    </>
  );
}

function MethodRow({ title, on, children, action }: { title: string; on: boolean; children: ReactNode; action?: ReactNode }) {
  const { c } = useTheme();
  return (
    <View style={{ flexDirection: "row", gap: 12, padding: 16, alignItems: "flex-start" }}>
      <View style={{ width: 8, height: 8, borderRadius: 4, marginTop: 7, backgroundColor: on ? c.pos : c.border }} />
      <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
        <T weight="medium">{title}</T>
        {children}
      </View>
      {action}
    </View>
  );
}

/** Admin setup for the ways the server reaches banks. Users never need it: they just pick their bank. */
function MethodsCard({ app, trInstalled }: { app: ObApp | undefined; trInstalled: boolean }) {
  const qc = useQueryClient();
  const st = useQuery({ queryKey: ["fints-product-id"], queryFn: () => get<ProductStatus>("/fints/product-id") });
  const [editing, setEditing] = useState(false);
  const [obSetup, setObSetup] = useState(false);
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
  const obOk = !!app?.set && app.libraries && app.active !== false && !app.error && app.redirect_registered !== false;
  return (
    <Card style={{ marginTop: 16 }}>
      <CardHeader title="Connection methods" subtitle="How your server reaches banks. Set up once; everyone then just picks their bank." />
      <Divider />
      <MethodRow title="FinTS: German banks directly" on={!!s?.set} action={!editing ? <Button title={s?.set ? "Change" : "Enter ID"} size="sm" variant="ghost" onPress={() => setEditing(true)} /> : undefined}>
        <T v="caption" tone="muted">
          {s?.set ? `Product ID set: ${s.length} characters, ending ${s.hint}.` : "Needs a FinTS product ID. Banks only talk to registered software; the registration is free (see the FinTS guide)."}
        </T>
      </MethodRow>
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
      <Divider inset={16} />
      <MethodRow
        title="Enable Banking: other banks and countries"
        on={obOk}
        action={app ? <Button title={app.set ? "Change" : "Set up"} size="sm" variant="ghost" onPress={() => setObSetup(true)} /> : undefined}
      >
        <T v="caption" tone="muted">
          {app?.set ? `Application ${app.name ? `“${app.name}”` : "set"}.` : "Banks without FinTS, such as Revolut, through your own free Enable Banking application."}
        </T>
        {app?.set && (app.error || app.active === false || app.redirect_registered === false) && (
          <T v="caption" tone="warn">
            {app.error ? app.error.replace(/[.!]?$/, ".") : app.active === false ? "The application isn't active yet." : "The redirect URL isn't registered with the application yet."} Tap Change for the steps.
          </T>
        )}
      </MethodRow>
      <Divider inset={16} />
      <MethodRow title="Trade Republic" on={trInstalled}>
        <T v="caption" tone="muted">
          {trInstalled ? "Through pytr, an unofficial client; it can stop working when Trade Republic changes something." : "Optional and not installed on your server: see the Trade Republic guide."}
        </T>
      </MethodRow>
      <ObAppSheet open={obSetup} app={app} onClose={() => setObSetup(false)} />
    </Card>
  );
}

// Enable Banking names the downloaded key after the application ID.
const APP_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

async function readKey(f: DocumentPicker.DocumentPickerAsset): Promise<string> {
  if (Platform.OS === "web" && f.file) return f.file.text();
  return new File(f.uri).text();
}

function ObAppSheet({ open, app, onClose }: { open: boolean; app: ObApp | undefined; onClose: () => void }) {
  const { c } = useTheme();
  const qc = useQueryClient();
  const toast = useToast();
  const [appId, setAppId] = useState("");
  const [key, setKey] = useState<{ name: string; text: string } | null>(null);
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setAppId(app?.app_id ?? "");
      setKey(null);
    }
  }
  const save = useMutation({
    mutationFn: (body: { app_id: string; private_key?: string }) => put<ObApp>("/open-banking/app", body),
    onSuccess: (data, body) => {
      qc.setQueryData(["open-banking-app"], data);
      toast(body.app_id ? "Application saved" : "Application removed");
      onClose();
    },
  });
  const pick = async () => {
    const r = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true, multiple: false });
    const f = r.assets?.[0];
    if (r.canceled || !f) return;
    try {
      const text = await readKey(f);
      if (!text.includes("PRIVATE KEY")) {
        toast("That isn't a private key file. Choose the .pem file Enable Banking downloaded.", { tone: "neg" });
        return;
      }
      setKey({ name: f.name, text });
      const stem = f.name.replace(/\.pem$/i, "");
      if (APP_ID.test(stem)) setAppId(stem);
    } catch (e) {
      toast((e as Error).message, { tone: "neg" });
    }
  };
  const remove = async () => {
    if (await confirm("Remove the application?", "Connected banks stop syncing until it's set up again.", "Remove")) save.mutate({ app_id: "" });
  };
  const steps = [
    "Sign up at enablebanking.com and register an application in the control panel, in the production environment. Let the browser generate the key: it downloads a .pem file.",
    "Add the redirect URL below.",
    "Link your own accounts there (“Activate by linking accounts”). That's the free restricted mode.",
    "Choose the .pem file here. The application ID fills in from its name.",
  ];
  return (
    <Sheet open={open} onClose={onClose} title="Enable Banking application" fill>
      <SheetBody>
        <View style={{ gap: 8 }}>
          {steps.map((t, i) => (
            <View key={i} style={{ flexDirection: "row", gap: 10 }}>
              <T v="small" tone="muted" num style={{ width: 16 }}>
                {i + 1}.
              </T>
              <T v="small" tone="muted" style={{ flex: 1 }}>
                {t}
              </T>
            </View>
          ))}
        </View>
        <Button title="Open enablebanking.com" icon={ExternalLink} onPress={() => Linking.openURL("https://enablebanking.com/")} />
        <Field label="Redirect URL" hint="Tap to copy, then paste it into the application's redirect URLs.">
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Copy redirect URL"
            onPress={() => Clipboard.setStringAsync(app?.redirect_url ?? "").then(() => toast("Redirect URL copied"))}
            style={{ flexDirection: "row", alignItems: "center", gap: 10, backgroundColor: c.surface2, borderRadius: 10, padding: 12 }}
          >
            <T v="small" style={{ flex: 1, fontFamily: "monospace" }} selectable>
              {app?.redirect_url ?? "…"}
            </T>
            <Copy size={16} color={c.muted} />
          </Pressable>
        </Field>
        <Field label="Private key" hint={key ? undefined : app?.set ? "Leave as is to keep the stored key." : "Stored encrypted on your server; never shown again."}>
          <Button title={key ? key.name : "Choose .pem file…"} icon={FileKey} onPress={pick} />
        </Field>
        <Field label="Application ID">
          <Input autoCapitalize="none" autoCorrect={false} value={appId} onChangeText={setAppId} placeholder="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee" style={{ fontFamily: "monospace" }} />
        </Field>
        <ErrorNote error={save.error} />
        <View style={{ flexDirection: "row", gap: 8 }}>
          <Button
            title="Save"
            variant="primary"
            flex
            loading={save.isPending}
            disabled={!appId.trim() || (!app?.set && !key)}
            onPress={() => save.mutate({ app_id: appId.trim(), ...(key ? { private_key: key.text } : {}) })}
          />
          {app?.set && <Button title="Remove" variant="ghost" onPress={remove} />}
        </View>
      </SheetBody>
    </Sheet>
  );
}

type Choice = { kind: "fints"; name: string; blz: string } | { kind: "tr" } | { kind: "ob"; bank: ObBank };
type Entry = { key: string; name: string; sortName: string; sub: string; icon: LucideIcon; logo?: string | null; beta?: boolean; choice: Choice };

/** The one way to add a connection: choose the bank, then log in the way that bank needs. */
function AddConnection({
  open,
  methods,
  isAdmin,
  onClose,
  onFints,
  onBroker,
  onBankUrl,
}: {
  open: boolean;
  methods: Methods;
  isAdmin: boolean;
  onClose: () => void;
  onFints: (b: Conn) => void;
  onBroker: (b: Broker) => void;
  onBankUrl: (url: string) => void;
}) {
  const { c } = useTheme();
  const [country, setCountry] = useState("DE");
  const [q, setQ] = useState("");
  const [choice, setChoice] = useState<Choice | null>(null);
  // A German bank Enable Banking lists can also be reached over FinTS; the user may switch.
  const [via, setVia] = useState<"ob" | "fints">("ob");
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setChoice(null);
      setQ("");
      setVia("ob");
    }
  }
  const banks = useQuery({
    queryKey: ["open-banking-banks", country],
    queryFn: () => get<ObBank[]>(`/open-banking/banks?country=${country}`),
    enabled: open && methods.ob,
    staleTime: 3600_000,
  });

  const term = q.trim().toLowerCase();
  // Germany alone has well over a thousand banks: sort them once, not on every keystroke.
  const all = useMemo(() => {
    const list: Entry[] = (banks.data ?? []).map((b) => ({
      key: `ob-${b.name}`,
      name: b.name,
      sortName: foldName(b.name),
      sub: "Approve on the bank's own page",
      icon: Landmark,
      logo: smallLogo(b.logo),
      beta: b.beta,
      choice: { kind: "ob", bank: b },
    }));
    if (methods.tr) list.push({ key: "tr", name: "Trade Republic", sortName: "trade republic", sub: "Broker · phone number and PIN", icon: TrendingUp, choice: { kind: "tr" } });
    return list.sort((x, y) => (x.sortName < y.sortName ? -1 : x.sortName > y.sortName ? 1 : 0));
  }, [banks.data, methods.tr]);
  const entries = useMemo(() => {
    const folded = foldName(term);
    return folded ? all.filter((e) => e.sortName.includes(folded)) : all;
  }, [all, term]);
  let byCode: Entry | null = null;
  if (methods.fints && country === "DE") {
    const blz = /^\d{8}$/.test(term) ? term : "";
    byCode = {
      key: "fints",
      sortName: "",
      name: blz ? `Bank code ${blz}` : term && !entries.length ? `Connect “${q.trim()}” by its bank code` : "Not listed? Use the bank code",
      sub: "Bank code and online-banking login (FinTS)",
      icon: Building2,
      choice: { kind: "fints", name: blz || !term ? "" : q.trim(), blz },
    };
  }
  const listRef = useRef<FlatList<Entry>>(null);
  const search = (text: string) => {
    setQ(text);
    listRef.current?.scrollToOffset({ offset: 0, animated: false });
  };
  const none = !methods.fints && !methods.ob && !methods.tr;
  const title = !choice ? "Add a bank" : choice.kind === "tr" ? "Trade Republic" : choice.kind === "ob" ? choice.bank.name : choice.name || "German bank";
  const back = () => {
    setChoice(null);
    setVia("ob");
  };

  return (
    <Sheet open={open} onClose={onClose} title={title} fill>
      {!none && !choice ? (
        <>
          <View style={{ paddingHorizontal: 24, paddingBottom: 12 }}>
            {methods.ob && (
              <Field label="Country" hint="Some banks are listed under their home country: Revolut under LT.">
                <Select value={country} title="Country" onChange={(v) => setCountry(v ?? "DE")} options={OB_COUNTRIES.map((x) => ({ value: x, label: x }))} />
              </Field>
            )}
            <SearchInput value={q} onChangeText={search} placeholder={methods.fints ? "Bank name or bank code" : "Search, e.g. Revolut"} />
          </View>
          <FlatList
            ref={listRef}
            data={entries}
            keyExtractor={(e) => e.key}
            keyboardShouldPersistTaps="handled"
            style={{ flexGrow: 0 }}
            contentContainerStyle={{ paddingHorizontal: 24, paddingBottom: 16 }}
            initialNumToRender={12}
            windowSize={7}
            renderItem={({ item, index }) => <BankRow entry={item} first={index === 0} last={index === entries.length - 1} onPick={setChoice} />}
            ListHeaderComponent={
              <>
                {banks.isLoading && <ActivityIndicator style={{ padding: 16 }} />}
                <ErrorNote error={banks.error} />
                {!banks.isLoading && !entries.length && !byCode && (
                  <T v="small" tone="muted" style={{ padding: 8 }}>
                    No bank by that name in {country}.
                  </T>
                )}
              </>
            }
            ListFooterComponent={byCode ? <BankRow entry={byCode} dashed onPick={setChoice} /> : undefined}
          />
        </>
      ) : (
        <SheetBody>
          {none || !choice ? (
            <T v="small" tone="muted">
              Your server can't reach any bank yet. {isAdmin ? "Set up a connection method under “Connection methods”." : "Ask an admin to set up bank sync."} Until then, import statements by file.
            </T>
          ) : (
            <>
              <Pressable accessibilityRole="button" onPress={back} style={{ flexDirection: "row", alignItems: "center", gap: 4, alignSelf: "flex-start", paddingVertical: 6, marginBottom: 8 }}>
                <ArrowLeft size={16} color={c.muted} />
                <T v="small" tone="muted">
                  All banks
                </T>
              </Pressable>
              {choice.kind === "tr" ? (
                <TrForm onCreated={onBroker} />
              ) : choice.kind === "fints" ? (
                <FintsForm name={choice.name} blz={choice.blz} onCreated={onFints} />
              ) : (
                <>
                  {methods.fints && choice.bank.country === "DE" && (
                    <Segmented
                      style={{ marginBottom: 16 }}
                      value={via}
                      onChange={setVia}
                      options={[
                        { value: "ob", label: "Bank's page" },
                        { value: "fints", label: "Bank code and PIN" },
                      ]}
                    />
                  )}
                  {via === "fints" ? <FintsForm key={choice.bank.name} name={choice.bank.name} blz="" onCreated={onFints} /> : <ObForm bank={choice.bank} onUrl={onBankUrl} />}
                </>
              )}
            </>
          )}
        </SheetBody>
      )}
    </Sheet>
  );
}

/** One bank to choose. Memoised, so typing in the search only renders rows that change. */
const BankRow = memo(function BankRow({ entry: e, first, last, dashed, onPick }: { entry: Entry; first?: boolean; last?: boolean; dashed?: boolean; onPick: (c: Choice) => void }) {
  const { c } = useTheme();
  const frame = dashed
    ? ({ borderWidth: 1, borderStyle: "dashed", borderRadius: 16, marginTop: 12 } as const)
    : {
        borderLeftWidth: 1,
        borderRightWidth: 1,
        ...(first && { borderTopWidth: 1, borderTopLeftRadius: 16, borderTopRightRadius: 16 }),
        ...(last && { borderBottomWidth: 1, borderBottomLeftRadius: 16, borderBottomRightRadius: 16 }),
      };
  return (
    <View style={[{ borderColor: c.border, overflow: "hidden" }, frame]}>
      {!dashed && !first && <Divider inset={14} />}
      <Pressable
        accessibilityRole="button"
        onPress={() => onPick(e.choice)}
        {...ripple(c.text)}
        style={({ pressed }) => ({ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 14, paddingVertical: 12, opacity: pressed ? 0.7 : 1 })}
      >
        <View style={{ width: 36, height: 36, borderRadius: 12, backgroundColor: c.surface2, alignItems: "center", justifyContent: "center" }}>
          {e.logo ? <Image source={e.logo} recyclingKey={e.key} style={{ width: 24, height: 24 }} contentFit="contain" /> : <e.icon size={18} color={c.muted} />}
        </View>
        <View style={{ flex: 1, minWidth: 0 }}>
          <T weight="medium" numberOfLines={1}>
            {e.name}
          </T>
          <T v="caption" tone="muted" numberOfLines={1}>
            {e.sub}
          </T>
        </View>
        {e.beta && <Badge>beta</Badge>}
        <ChevronRight size={18} color={c.faint} />
      </Pressable>
    </View>
  );
});

function ObForm({ bank, onUrl }: { bank: ObBank; onUrl: (url: string) => void }) {
  const [business, setBusiness] = useState(false);
  const connect = useMutation({
    mutationFn: () =>
      post<{ url: string }>("/open-banking/connections", {
        aspsp_name: bank.name,
        aspsp_country: bank.country,
        psu_type: business ? "business" : "personal",
        app: true,
      }),
    onSuccess: (r) => onUrl(r.url),
  });
  return (
    <>
      <T v="small" tone="muted" style={{ marginBottom: 14 }}>
        You log in and approve read-only access on {bank.name}'s own page (or in its app), then come back here. Tallied never sees your password. Access lasts up to 180 days; your transactions pass through Enable Banking, a
        licensed open-banking service.
      </T>
      {bank.psu_types.includes("business") && (
        <Field label="Account type">
          <Select
            value={business ? "business" : "personal"}
            title="Account type"
            onChange={(v) => setBusiness(v === "business")}
            options={[...(bank.psu_types.includes("personal") ? [{ value: "personal", label: "Personal" }] : []), { value: "business", label: "Business" }]}
          />
        </Field>
      )}
      <ErrorNote error={connect.error} />
      <Button title={`Continue to ${bank.name}`} icon={ExternalLink} variant="primary" size="lg" loading={connect.isPending} onPress={() => connect.mutate()} />
    </>
  );
}

function FintsForm({ name, blz, onCreated }: { name: string; blz: string; onCreated: (c: Conn) => void }) {
  const { c } = useTheme();
  const [step, setStep] = useState<"login" | "mechanism">("login");
  const [f, setF] = useState({ name, blz, server_url: suggestUrl(blz) ?? "", login: "", customer_id: "", pin: "" });
  const [conn, setConn] = useState<Conn | null>(null);
  const [mechs, setMechs] = useState<Mech[]>([]);
  const [mech, setMech] = useState("");
  const [media, setMedia] = useState<string[]>([]);
  const [medium, setMedium] = useState("");
  const create = useMutation({
    mutationFn: async () => {
      const b = await post<Conn>("/bank-connections", { ...f, name: f.name.trim() || `Bank ${f.blz}`, customer_id: f.customer_id || null });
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
  return step === "login" ? (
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
      <Field label="Online-banking PIN" hint="Stored encrypted on your server.">
        <Input value={f.pin} onChangeText={set("pin")} secureTextEntry autoComplete="current-password" />
      </Field>
      <ErrorNote error={create.error} />
      <Button title="Continue" variant="primary" size="lg" loading={create.isPending} disabled={f.blz.length !== 8 || !f.server_url || !f.login || !f.pin} onPress={() => create.mutate()} />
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

function TrForm({ onCreated }: { onCreated: (b: Broker) => void }) {
  const [f, setF] = useState({ phone: "", pin: "" });
  const create = useMutation({
    mutationFn: () => post<Broker>("/broker-connections", { name: "Trade Republic", phone: normalizePhone(f.phone), pin: f.pin }),
    onSuccess: onCreated,
  });
  const set = (k: keyof typeof f) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  return (
    <>
      <T v="small" tone="muted" style={{ marginBottom: 14 }}>
        Tallied logs in like Trade Republic's web app, through the open-source client pytr. Trade Republic doesn't offer this officially, so it can stop working when they change something. Buys, sells and savings plans are
        booked as transfers to a depot account.
      </T>
      <Field label="Phone number" hint="The one you log in with, e.g. +49 151 23456789.">
        <Input value={f.phone} onChangeText={set("phone")} keyboardType="phone-pad" autoComplete="tel" textContentType="telephoneNumber" placeholder="+49…" />
      </Field>
      <Field label="PIN" hint="Your 4-digit Trade Republic PIN. Stored encrypted on your server.">
        <Input value={f.pin} onChangeText={(v) => set("pin")(v.replace(/\D/g, "").slice(0, 4))} keyboardType="number-pad" secureTextEntry autoComplete="current-password" />
      </Field>
      <ErrorNote error={create.error} />
      <Button title="Continue to login" variant="primary" size="lg" loading={create.isPending} disabled={!isPhone(f.phone) || f.pin.length !== 4} onPress={() => create.mutate()} />
    </>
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

// --- other banks (Enable Banking) ---------------------------------------------------------------

type ObApp = {
  set: boolean;
  app_id?: string | null;
  redirect_url?: string;
  libraries: boolean;
  name?: string;
  active?: boolean;
  redirect_registered?: boolean;
  error?: string;
};
type ObConn = {
  id: number;
  name: string;
  aspsp_name: string;
  aspsp_country: string;
  has_session: boolean;
  valid_until: string | null;
  status: string;
  status_message: string | null;
  last_success_at: string | null;
  accounts: { key: string; ignored: boolean }[];
  enabled: boolean;
};
type ObBank = {
  name: string;
  country: string;
  logo: string | null;
  beta: boolean;
  psu_types: string[];
};

const OB_COUNTRIES = ["DE", "AT", "BE", "BG", "CY", "CZ", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE", "IS", "IT", "LI", "LT", "LU", "LV", "MT", "NL", "NO", "PL", "PT", "RO", "SE", "SI", "SK", "GB"];

type ObSyncState = {
  phase: "idle" | "running" | "done" | "error";
  result?: SyncOk;
  error?: unknown;
};

function ObSyncSheet({ conn, auto, onClose }: { conn: ObConn | null; auto: boolean; onClose: () => void }) {
  const { c } = useTheme();
  const [state, setState] = useState<ObSyncState>({ phase: "idle" });
  const [history, setHistory] = useState("");
  const [shown, setShown] = useState(conn);
  const alive = useRef(true);
  const refresh = useLedgerRefresh();
  if (conn !== shown) {
    setShown(conn);
    setState({ phase: auto && conn ? "running" : "idle" });
    setHistory("");
  }
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const send = (target: ObConn, days: string) =>
    post<SyncOk>(`/open-banking/connections/${target.id}/sync`, days ? { history_days: Number(days) } : {}).then(
      (r) => {
        if (!alive.current) return;
        refresh();
        setState({ phase: "done", result: r });
      },
      (e) => alive.current && setState({ phase: "error", error: e }),
    );
  const run = (target: ObConn, days: string) => {
    setState({ phase: "running" });
    send(target, days);
  };
  // Right after an approval the first sync starts by itself (the sheet opens as "running").
  useEffect(() => {
    if (conn && auto) send(conn, "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conn, auto]);

  return (
    <Sheet open={!!conn} onClose={onClose} title={conn ? `Sync ${conn.name}` : "Sync"}>
      <SheetBody>
        {state.phase === "idle" && conn && (
          <>
            <T v="small" tone="muted" style={{ marginBottom: 14 }}>
              Tallied reads your transactions since the last sync
              {conn.last_success_at ? "" : " (the first time: as far back as the bank allows)"} and the balances.
            </T>
            {conn.last_success_at && (
              <Field label="Read again">
                <Select
                  value={history}
                  onChange={(v) => setHistory(v ?? "")}
                  title="Read again"
                  options={[
                    { value: "", label: "Since last sync" },
                    { value: "90", label: "Last 90 days" },
                    { value: "730", label: "Last 2 years" },
                  ]}
                />
              </Field>
            )}
            <Button title="Start sync" variant="primary" size="lg" icon={RefreshCw} onPress={() => run(conn, history)} />
          </>
        )}
        {state.phase === "running" && (
          <View style={{ alignItems: "center", paddingVertical: 36, gap: 14 }}>
            <ActivityIndicator size="large" color={c.accent} />
            <T tone="muted" style={{ textAlign: "center" }}>
              Reading from {conn?.aspsp_name}… the first time can take a minute.
            </T>
          </View>
        )}
        {state.phase === "done" && state.result && (
          <>
            <View style={{ alignItems: "center", marginBottom: 14 }}>
              <CheckCircle2 size={40} color={c.accent} />
              <T v="heading" style={{ marginTop: 8 }}>
                {state.result.stats.created ?? 0} new transaction
                {state.result.stats.created === 1 ? "" : "s"}
              </T>
            </View>
            <Card style={{ marginBottom: 14 }}>
              {state.result.accounts.map((x, i) => (
                <View key={x.name}>
                  {i > 0 && <Divider inset={16} />}
                  <View
                    style={{
                      flexDirection: "row",
                      alignItems: "center",
                      padding: 14,
                      gap: 8,
                    }}
                  >
                    <T style={{ flex: 1 }} numberOfLines={1}>
                      {x.name}
                    </T>
                    {x.created && <Badge tone="accent">new</Badge>}
                    <T v="caption" tone={x.in_sync ? "muted" : "warn"}>
                      {x.imported} new
                      {x.bank_balance === null ? "" : x.in_sync ? " · balance matches" : " · balance differs"}
                    </T>
                  </View>
                </View>
              ))}
            </Card>
            <Button title="Done" variant="primary" onPress={onClose} />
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
