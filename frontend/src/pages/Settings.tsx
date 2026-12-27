import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  type LucideIcon,
  ArrowLeft,
  Bell,
  Bot,
  Building2,
  ChevronRight,
  Copy,
  Download,
  History,
  ExternalLink,
  KeyRound,
  Landmark,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Smartphone,
  Trash2,
  TrendingUp,
  User as UserIcon,
  Users,
} from "lucide-react";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { NavLink, useParams, useSearchParams } from "react-router";
import { useToast } from "@/components/toast";
import { CurrencySelect } from "@/components/CurrencySelect";
import { Badge, Button, Card, CardHeader, Dialog, Empty, ErrorNote, Field, Input, PageHeader, Select, Spinner, Toggle } from "@/components/ui";
import { ApiError, del, get, patch, post, put } from "@/lib/api";
import { DEMO } from "@/lib/demo";
import { cx, date, numberLocaleChoice, parseAmount, relDays, setNumberLocale, timeAgo } from "@/lib/format";
import { useLedgerRefresh, useMe, useMeta } from "@/lib/queries";

const SECTIONS = [
  { id: "", label: "Profile", icon: UserIcon },
  { id: "banks", label: "Bank connections", icon: Building2 },
  { id: "notifications", label: "Notifications", icon: Bell },
  { id: "tokens", label: "API & assistants", icon: KeyRound },
  { id: "audit", label: "Activity log", icon: History },
  { id: "users", label: "Users", icon: Users, admin: true },
];

export default function Settings() {
  // The demo has no server to connect a bank to, send notifications or hand out tokens.
  const chosen = useParams().section ?? "";
  const section = DEMO ? "" : chosen;
  const { data: me } = useMe();
  return (
    <div>
      <PageHeader title="Settings" />
      <div className="grid gap-6 lg:grid-cols-[220px_1fr]">
        <nav className="-mx-1 flex gap-1 overflow-x-auto lg:mx-0 lg:flex-col">
          {SECTIONS.filter((s) => (DEMO ? !s.id : !s.admin || me?.is_admin)).map((s) => (
            <NavLink
              key={s.id}
              to={`/settings${s.id ? `/${s.id}` : ""}`}
              end
              className={({ isActive }) =>
                cx("flex h-10 shrink-0 items-center gap-2.5 rounded-xl px-3 text-sm font-medium", isActive ? "bg-surface-2 text-ink" : "text-muted hover:text-ink")
              }
            >
              <s.icon className="size-4" /> {s.label}
            </NavLink>
          ))}
        </nav>
        <div className="min-w-0 space-y-6">
          {section === "" && <Profile />}
          {section === "banks" && <Banks />}
          {section === "notifications" && <Notifications />}
          {section === "tokens" && <Tokens />}
          {section === "audit" && <Audit />}
          {section === "users" && me?.is_admin && <UsersAdmin meId={me.id} />}
        </div>
      </div>
    </div>
  );
}

// --- profile -----------------------------------------------------------------------------------

function Profile() {
  const { data: me } = useMe();
  const { data: meta } = useMeta();
  const qc = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [currency, setCurrency] = useState("EUR");
  const [numbers, setNumbers] = useState(numberLocaleChoice() ?? "");
  useEffect(() => {
    if (me) {
      setName(me.name);
      setCurrency(me.currency);
    }
  }, [me]);
  const save = useMutation({
    // The number format also sets the locale the server uses for push notifications.
    mutationFn: () => patch("/auth/me", { name, currency: currency === me?.currency ? undefined : currency, locale: (numbers || navigator.language).startsWith("de") ? "de" : "en" }),
    onSuccess: () => {
      const changed = numbers !== (numberLocaleChoice() ?? "");
      setNumberLocale(numbers || null);
      if (changed) window.location.reload();
      else (qc.invalidateQueries({ queryKey: ["me"] }), toast.ok("Saved"));
    },
  });
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const changePw = useMutation({ mutationFn: () => post("/auth/password", pw), onSuccess: () => (setPw({ current_password: "", new_password: "" }), toast.ok("Password changed")) });
  return (
    <>
      <Card>
        <CardHeader title="You" subtitle={me?.username} />
        <form className="grid gap-4 px-5 pb-5 sm:grid-cols-2" onSubmit={(e) => (e.preventDefault(), save.mutate())}>
          <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Main currency"><CurrencySelect value={currency} onChange={setCurrency} /></Field>
          <Field label="Number format">
            <Select value={numbers} onChange={(e) => setNumbers(e.target.value)}>
              <option value="">Automatic (this browser: {new Intl.NumberFormat(navigator.language, { style: "currency", currency }).format(1234.56)})</option>
              <option value="de-DE">1.234,56 € (German)</option>
              <option value="en-IE">€1,234.56 (English)</option>
            </Select>
          </Field>
          <div className="sm:col-span-2"><Button variant="primary" type="submit" loading={save.isPending}>Save</Button></div>
        </form>
      </Card>
      <Alerts />
      {!DEMO && (
        <>
          <Card>
            <CardHeader title="Password" />
            <form className="grid gap-4 px-5 pb-5 sm:grid-cols-2" onSubmit={(e) => (e.preventDefault(), changePw.mutate())}>
              <Field label="Current password"><Input type="password" autoComplete="current-password" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></Field>
              <Field label="New password"><Input type="password" autoComplete="new-password" minLength={10} value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
              <div className="sm:col-span-2"><ErrorNote error={changePw.error} /><Button type="submit" loading={changePw.isPending}>Change password</Button></div>
            </form>
          </Card>
          <Card>
            <CardHeader title="Your data" subtitle="Download everything, any time. Bank PINs and tokens are never included." />
            <div className="flex flex-wrap gap-2 px-5 pb-5">
              <Button icon={Download} onClick={() => window.location.assign("/api/export/transactions.csv")}>Transactions (CSV)</Button>
              <Button icon={Download} onClick={() => window.location.assign("/api/export/tallied.json")}>Everything (JSON)</Button>
            </div>
          </Card>
          <ResetData username={me?.username ?? ""} />
          <DeleteAccount username={me?.username ?? ""} />
          <p className="text-center text-xs text-faint">Tallied {meta?.version} · <a className="hover:underline" href="/api/docs" target="_blank" rel="noreferrer">API docs</a></p>
        </>
      )}
    </>
  );
}

/** Delete all finance data and start over; the login stays. */
function ResetData({ username }: { username: string }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [confirmText, setConfirmText] = useState("");
  const reset = useMutation({
    mutationFn: () => post("/auth/me/reset", { confirm: confirmText }),
    onSuccess: () => {
      qc.invalidateQueries();
      setOpen(false);
      setConfirmText("");
      toast.ok("All data deleted. You're starting fresh.");
    },
  });
  return (
    <Card>
      <CardHeader
        title="Start over"
        subtitle="Deletes all accounts, transactions, imports, budgets, subscriptions, rules, tags and bank connections, and resets categories to the defaults. Your login, password, API tokens and notification settings stay."
        action={!open ? <Button size="sm" variant="danger" icon={Trash2} onClick={() => setOpen(true)}>Reset all data</Button> : undefined}
      />
      {open && (
        <form className="space-y-3 px-5 pb-5" onSubmit={(e) => (e.preventDefault(), reset.mutate())}>
          <Field label={`Type ${username} to confirm`} hint="This can't be undone. Download your data above first if you might want it back.">
            <Input autoFocus autoComplete="off" spellCheck={false} value={confirmText} onChange={(e) => setConfirmText(e.target.value)} />
          </Field>
          <ErrorNote error={reset.error} />
          <div className="flex gap-2">
            <Button type="submit" variant="danger" loading={reset.isPending} disabled={confirmText.trim().toLowerCase() !== username.toLowerCase()}>
              Delete everything
            </Button>
            <Button type="button" variant="ghost" onClick={() => (setOpen(false), setConfirmText(""), reset.reset())}>Cancel</Button>
          </div>
        </form>
      )}
    </Card>
  );
}

/** Delete the signed-in account and everything in it. */
function DeleteAccount({ username }: { username: string }) {
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ confirm: "", password: "" });
  const remove = useMutation({
    mutationFn: () => post("/auth/me/delete", f),
    onSuccess: () => window.location.assign("/login"),
  });
  return (
    <Card>
      <CardHeader
        title="Delete account"
        subtitle="Deletes this account and everything in it: all data, API tokens, notification channels and the activity log. You'll be signed out."
        action={!open ? <Button size="sm" variant="danger" icon={Trash2} onClick={() => setOpen(true)}>Delete account</Button> : undefined}
      />
      {open && (
        <form className="grid gap-4 px-5 pb-5 sm:grid-cols-2" onSubmit={(e) => (e.preventDefault(), remove.mutate())}>
          <Field label={`Type ${username} to confirm`}>
            <Input autoComplete="off" spellCheck={false} value={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.value })} />
          </Field>
          <Field label="Password">
            <Input type="password" autoComplete="current-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
          </Field>
          <div className="sm:col-span-2">
            <ErrorNote error={remove.error} />
            <div className="flex gap-2">
              <Button type="submit" variant="danger" loading={remove.isPending} disabled={f.confirm.trim().toLowerCase() !== username.toLowerCase()}>
                Delete my account
              </Button>
              <Button type="button" variant="ghost" onClick={() => (setOpen(false), setF({ confirm: "", password: "" }), remove.reset())}>Cancel</Button>
            </div>
          </div>
        </form>
      )}
    </Card>
  );
}

/** Thresholds the server's checks read from the user's settings. */
function Alerts() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const toast = useToast();
  const [f, setF] = useState({ forecast_min_balance: "", notify_min_amount: "" });
  useEffect(() => {
    if (me)
      setF({
        forecast_min_balance: (me.settings.forecast_min_balance as string | null) ?? "",
        notify_min_amount: (me.settings.notify_min_amount as string | null) ?? "",
      });
  }, [me]);
  const save = useMutation({
    mutationFn: () =>
      patch("/auth/me", {
        settings: {
          forecast_min_balance: parseAmount(f.forecast_min_balance) || null,
          notify_min_amount: parseAmount(f.notify_min_amount) || null,
        },
      }),
    onSuccess: () => (qc.invalidateQueries({ queryKey: ["me"] }), toast.ok("Saved")),
  });
  return (
    <Card>
      <CardHeader title="Alerts" subtitle="Where notifications go is set under Notifications." />
      <form className="grid gap-4 px-5 pb-5 sm:grid-cols-2" onSubmit={(e) => (e.preventDefault(), save.mutate())}>
        <Field label="Warn when my balance may drop below" hint="Checked daily against the 30-day forecast. Empty: off.">
          <Input inputMode="decimal" placeholder="e.g. 200" value={f.forecast_min_balance} onChange={(e) => setF({ ...f, forecast_min_balance: e.target.value })} />
        </Field>
        <Field label="Notify about transactions from" hint="Smaller ones are not announced (they still appear in Transactions). Empty: all.">
          <Input inputMode="decimal" placeholder="e.g. 50" value={f.notify_min_amount} onChange={(e) => setF({ ...f, notify_min_amount: e.target.value })} />
        </Field>
        <div className="sm:col-span-2"><ErrorNote error={save.error} /><Button variant="primary" type="submit" loading={save.isPending}>Save</Button></div>
      </form>
    </Card>
  );
}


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
/** The 4th digit of a German bank code is the banking group; 6 and 9 are the cooperative
 *  banks, which nearly all share one FinTS server. */
function suggestUrl(blz: string): string | null {
  return /^\d{3}[69]\d{4}$/.test(blz) ? "https://fints1.atruvia.de/cgi-bin/hbciservlet" : null;
}

type Challenge = { status: "tan_required"; token: string; challenge: string; decoupled: boolean; image: string | null };
type SyncOk = {
  status: "ok";
  accounts: { name: string; imported: number; created: boolean; in_sync: boolean; bank_balance: string | null; holdings?: number }[];
  stats: { created: number };
};

const days = (until: string | null) => (until ? Math.round((new Date(until).getTime() - Date.now()) / 86400000) : null);

function StatusBadge({ status }: { status: string }) {
  if (status === "ok") return <Badge tone="pos">connected</Badge>;
  if (status === "tan_required" || status === "auth_required") return <Badge tone="warn">approval needed</Badge>;
  if (status === "login_required") return <Badge tone="warn">login needed</Badge>;
  if (status === "error") return <Badge tone="neg">error</Badge>;
  return <Badge>not synced yet</Badge>;
}

/** One list for every connection, however it talks to the bank, and one way to add one: the
 *  plus button. Which method a bank uses only shows up as a small label. */
function Banks() {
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
  const [syncOb, setSyncOb] = useState<ObConn | null>(null);
  const [autoStart, setAutoStart] = useState(false);
  const [params, setParams] = useSearchParams();
  const toast = useToast();

  const methods = {
    fints: !!meta?.fints_enabled,
    ob: !!obApp.data?.set && !!obApp.data.libraries,
    tr: !!trAvailable.data?.traderepublic,
  };

  // ?add opens the dialog (from the dashboard); the bank's approval page comes back with
  // ?open_banking_connected or ?open_banking_error.
  useEffect(() => {
    if (params.has("add")) {
      setAdding(true);
      setParams({}, { replace: true });
      return;
    }
    const id = Number(params.get("open_banking"));
    const error = params.get("open_banking_error");
    const connected = params.get("open_banking_connected");
    if (!error && !connected) return;
    if (error) toast.error(error);
    if (connected && obConns.data) {
      const c = obConns.data.find((x) => x.id === id);
      if (c) (setAutoStart(true), setSyncOb(c));
    }
    if (error || obConns.data) setParams({}, { replace: true });
  }, [params, obConns.data, setParams, toast]);

  const removeOpts = (path: string, refetch: () => unknown) => ({
    mutationFn: (id: number) => del(`${path}/${id}`),
    onSuccess: () => (refetch(), toast.ok("Connection removed")),
    onError: (e: unknown) => toast.error(e),
  });
  const removeFints = useMutation(removeOpts("/bank-connections", fints.refetch));
  const removeBroker = useMutation(removeOpts("/broker-connections", brokers.refetch));
  const removeOb = useMutation(removeOpts("/open-banking/connections", obConns.refetch));
  const renew = useMutation({
    mutationFn: (id: number) => post<{ url: string }>(`/open-banking/connections/${id}/authorize`, { language: lang() }),
    onSuccess: (r) => toBank(r.url),
    onError: (e) => toast.error(e),
  });

  type Row = { key: string; name: string; icon: LucideIcon; via: string; status: string; detail: ReactNode; message: string | null; actions: ReactNode };
  const rows: Row[] = [];
  const removeButton = (name: string, pending: boolean, onRemove: () => void, extra = "") => (
    <Button
      size="sm"
      variant="ghost"
      icon={Trash2}
      aria-label={`Remove ${name}`}
      title="Remove connection"
      loading={pending}
      onClick={() => confirm(`Remove the connection to ${name}?${extra} Its accounts and transactions stay.`) && onRemove()}
    />
  );
  const lastSync = (at: string | null) => (at ? <>Last sync {timeAgo(at)}</> : "Never synced");
  const valid = (d: number | null) => d !== null && <> · approval valid {d > 0 ? `for ${d} more days` : "— renew now"}</>;

  for (const c of fints.data ?? []) {
    rows.push({
      key: `fints-${c.id}`,
      name: c.name,
      icon: Building2,
      via: "FinTS",
      status: c.status,
      detail: <>{lastSync(c.last_success_at)}{valid(days(c.sca_valid_until))}</>,
      message: c.status_message,
      actions: (
        <>
          <Button size="sm" icon={RefreshCw} onClick={() => setSyncFints(c)}>Sync now</Button>
          {removeButton(c.name, removeFints.isPending && removeFints.variables === c.id, () => removeFints.mutate(c.id))}
        </>
      ),
    });
  }
  for (const c of obConns.data ?? []) {
    const d = days(c.valid_until);
    const needsApproval = c.status === "auth_required" || !c.has_session || (d !== null && d <= 14);
    rows.push({
      key: `ob-${c.id}`,
      name: c.name,
      icon: Landmark,
      via: "Enable Banking",
      status: c.status,
      detail: (
        <>
          {c.accounts.filter((x) => !x.ignored).length} accounts · {lastSync(c.last_success_at)}
          {c.has_session && valid(d)}
        </>
      ),
      message: c.status_message,
      actions: (
        <>
          {needsApproval && methods.ob && (
            <Button size="sm" variant="primary" icon={ExternalLink} loading={renew.isPending && renew.variables === c.id} onClick={() => renew.mutate(c.id)}>
              {c.has_session ? "Renew" : "Approve"}
            </Button>
          )}
          {c.has_session && c.status !== "auth_required" && (
            <Button size="sm" icon={RefreshCw} disabled={!methods.ob} onClick={() => (setAutoStart(false), setSyncOb(c))}>Sync now</Button>
          )}
          {removeButton(c.name, removeOb.isPending && removeOb.variables === c.id, () => removeOb.mutate(c.id), " Access at the bank ends.")}
        </>
      ),
    });
  }
  for (const c of brokers.data ?? []) {
    rows.push({
      key: `tr-${c.id}`,
      name: c.name,
      icon: TrendingUp,
      via: "pytr",
      status: c.status,
      detail: <>{c.phone_hint} · {lastSync(c.last_success_at)}</>,
      message: c.status_message,
      actions: (
        <>
          <Button size="sm" icon={RefreshCw} onClick={() => setSyncBroker(c)}>{c.status === "login_required" ? "Log in and sync" : "Sync now"}</Button>
          {removeButton(c.name, removeBroker.isPending && removeBroker.variables === c.id, () => removeBroker.mutate(c.id))}
        </>
      ),
    });
  }
  rows.sort((a, b) => a.name.localeCompare(b.name));
  const loading = fints.isLoading || obConns.isLoading || brokers.isLoading;
  const add = <Button size="sm" variant="primary" icon={Plus} onClick={() => setAdding(true)}>Add</Button>;

  return (
    <>
      <Card>
        <CardHeader title="Bank connections" subtitle="Banks, cards and brokers, all read-only. Tallied can never move money." action={rows.length ? add : undefined} />
        {loading ? (
          <div className="flex justify-center pb-8 pt-4"><Spinner className="size-6" /></div>
        ) : rows.length === 0 ? (
          <Empty
            icon={Building2}
            title="No banks connected yet"
            action={<Button variant="primary" icon={Plus} onClick={() => setAdding(true)}>Add a bank</Button>}
          >
            Pick your bank, log in once, and Tallied keeps balances and transactions up to date.
          </Empty>
        ) : (
          <ul className="divide-y divide-line/60 pb-2">
            {rows.map((r) => (
              <li key={r.key} className="flex flex-wrap items-center gap-3 px-5 py-4">
                <span className="inline-flex size-10 items-center justify-center rounded-xl bg-surface-2"><r.icon className="size-5 text-muted" /></span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2 font-medium">
                    {r.name}
                    <StatusBadge status={r.status} />
                  </span>
                  <span className="block text-xs text-muted">
                    <span className="text-faint">{r.via}</span> · {r.detail}
                  </span>
                  {r.message && <span className="mt-1 block text-xs text-neg">{r.message}</span>}
                </span>
                {r.actions}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card className="flex gap-4 p-5 text-sm text-muted">
        <ShieldCheck className="size-6 shrink-0 text-accent" />
        <p>
          Tallied only reads accounts, balances and transactions; payments, orders and transfers are blocked in code. PINs and logins are stored encrypted on this
          server. Banks ask you to approve access again every 90 to 180 days; Tallied reminds you when that's due.
        </p>
      </Card>
      {me?.is_admin && <Methods app={obApp.data} trInstalled={methods.tr} />}
      <AddConnection
        open={adding}
        methods={methods}
        isAdmin={!!me?.is_admin}
        onClose={() => setAdding(false)}
        onFints={(c) => (setAdding(false), fints.refetch(), setSyncFints(c))}
        onBroker={(c) => (setAdding(false), brokers.refetch(), setSyncBroker(c))}
      />
      <SyncDialog conn={syncFints} onClose={() => (setSyncFints(null), fints.refetch())} />
      <BrokerSyncDialog conn={syncBroker} onClose={() => (setSyncBroker(null), brokers.refetch())} />
      <ObSyncDialog conn={syncOb} autoStart={autoStart} onClose={() => (setSyncOb(null), setAutoStart(false), obConns.refetch())} />
    </>
  );
}

type ProductStatus = { set: boolean; hint: string | null; length: number };

function MethodRow({ title, on, children, action }: { title: string; on: boolean; children: ReactNode; action?: ReactNode }) {
  return (
    <li className="flex items-start gap-3 px-5 py-4">
      <span className={cx("mt-1.5 size-2 shrink-0 rounded-full", on ? "bg-pos" : "bg-line")} />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-medium">{title}</span>
        <span className="block space-y-1 text-xs text-muted">{children}</span>
      </span>
      {action}
    </li>
  );
}

/** Admin setup for the ways Tallied can reach banks. Users never need to see this: they just
 *  pick their bank. */
function Methods({ app, trInstalled }: { app: ObApp | undefined; trInstalled: boolean }) {
  const qc = useQueryClient();
  const st = useQuery({ queryKey: ["fints-product-id"], queryFn: () => get<ProductStatus>("/fints/product-id") });
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const [obSetup, setObSetup] = useState(false);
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
    <Card>
      <CardHeader title="Connection methods" subtitle="How this server reaches banks. Set up once; everyone then just picks their bank." />
      <ul className="divide-y divide-line/60 border-t border-line/60">
        <MethodRow
          title="FinTS: German banks directly"
          on={!!s?.set}
          action={!editing && <Button size="sm" onClick={() => setEditing(true)}>{s?.set ? "Change" : "Enter ID"}</Button>}
        >
          <span className="block">
            {s?.set ? `Product ID set: ${s.length} characters, ending ${s.hint}.` : "Needs a FinTS product ID. Banks only talk to registered software; the registration is free (see the FinTS guide)."}
          </span>
        </MethodRow>
        {editing && (
          <li className="px-5 pb-5">
            <form className="space-y-3" onSubmit={(e) => (e.preventDefault(), save.mutate(value))}>
              <Field label="Registration ID" hint="Exactly as in the registration email or letter; spaces are ignored. It's stored encrypted and never shown again.">
                <Input required autoFocus autoComplete="off" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)} className="font-mono" />
              </Field>
              <ErrorNote error={save.error} />
              <div className="flex flex-wrap gap-2">
                <Button type="submit" variant="primary" loading={save.isPending}>Save</Button>
                <Button type="button" variant="ghost" onClick={() => (setEditing(false), save.reset())}>Cancel</Button>
                {s?.set && <Button type="button" variant="ghost" className="ml-auto" onClick={() => save.mutate("")}>Remove</Button>}
              </div>
            </form>
          </li>
        )}
        <MethodRow
          title="Enable Banking: other banks and countries"
          on={!!app?.set && app.libraries && app.active !== false && !app.error}
          action={<Button size="sm" onClick={() => setObSetup(true)}>{app?.set ? "Change" : "Set up"}</Button>}
        >
          <span className="block">
            {app?.set ? (
              <>Application {app.name ? <>“{app.name}”</> : app.app_id}{app.environment && <> · {app.environment.toLowerCase()}</>}</>
            ) : (
              "Banks without FinTS, such as Revolut, through a licensed open-banking service. Needs your own free application (see the open banking guide)."
            )}
          </span>
          {app?.error && <span className="block text-neg">{app.error}</span>}
          {app?.active === false && <span className="block text-warn">The application isn't active yet: link your accounts in Enable Banking's control panel (restricted mode).</span>}
          {app?.redirect_registered === false && (
            <span className="block text-warn">
              Add this redirect URL to the application in Enable Banking's control panel: <code className="break-all">{app.redirect_url}</code>
            </span>
          )}
        </MethodRow>
        <MethodRow title="Trade Republic" on={trInstalled}>
          <span className="block">
            {trInstalled
              ? "Through pytr, an unofficial client; it can stop working when Trade Republic changes something."
              : "Optional and not installed on this server: see the Trade Republic guide."}
          </span>
        </MethodRow>
      </ul>
      <ObAppDialog open={obSetup} app={app} onClose={() => setObSetup(false)} />
    </Card>
  );
}

type Methods = { fints: boolean; ob: boolean; tr: boolean };
type Choice = { kind: "fints"; name: string; blz: string } | { kind: "tr" } | { kind: "ob"; bank: ObBank };
type Entry = { key: string; name: string; sub: string; icon: LucideIcon; beta?: boolean; choice: Choice };
/** Rows the bank list shows at first and adds when scrolled near its end. */
const BANK_PAGE = 60;

/** The one way to add a connection: choose the bank, then log in the way that bank needs. */
function AddConnection({
  open,
  methods,
  isAdmin,
  onClose,
  onFints,
  onBroker,
}: {
  open: boolean;
  methods: Methods;
  isAdmin: boolean;
  onClose: () => void;
  onFints: (c: Conn) => void;
  onBroker: (c: Broker) => void;
}) {
  const [country, setCountry] = useState("DE");
  const [q, setQ] = useState("");
  const [choice, setChoice] = useState<Choice | null>(null);
  // A German bank Enable Banking lists can also be reached over FinTS; the user may switch.
  const [viaFints, setViaFints] = useState(false);
  useEffect(() => {
    if (open) (setChoice(null), setQ(""), setViaFints(false));
  }, [open]);
  const banks = useQuery({
    queryKey: ["open-banking-banks", country],
    queryFn: () => get<ObBank[]>(`/open-banking/banks?country=${country}`),
    enabled: open && methods.ob,
    staleTime: 3600_000,
  });

  const term = q.trim().toLowerCase();
  // Germany alone has well over a thousand banks: sort them once, not on every keystroke, and
  // only put the rows near the scroll position in the page. (No logos: the server's
  // Content-Security-Policy only allows its own images.)
  const all = useMemo(() => {
    const list: Entry[] = (banks.data ?? []).map((b) => ({ key: `ob-${b.name}`, name: b.name, sub: "Approve on the bank's own page", icon: Landmark, beta: b.beta, choice: { kind: "ob", bank: b } }));
    if (methods.tr) list.push({ key: "tr", name: "Trade Republic", sub: "Broker · phone number and PIN", icon: TrendingUp, choice: { kind: "tr" } });
    const { compare } = new Intl.Collator();
    return list.sort((x, y) => compare(x.name, y.name));
  }, [banks.data, methods.tr]);
  const entries = useMemo(() => all.filter((e) => e.name.toLowerCase().includes(term)), [all, term]);
  const [limit, setLimit] = useState(BANK_PAGE);
  const listRef = useRef<HTMLUListElement>(null);
  useEffect(() => {
    setLimit(BANK_PAGE);
    listRef.current?.scrollTo(0, 0);
  }, [term, country, open]);
  let byCode: Entry | null = null;
  if (methods.fints && country === "DE") {
    const blz = /^\d{8}$/.test(term) ? term : "";
    byCode = {
      key: "fints",
      name: blz ? `Bank code ${blz}` : term && !entries.length ? `Connect “${q.trim()}” by its bank code` : "Not listed? Use the bank code",
      sub: "Bank code and online-banking login (FinTS)",
      icon: Building2,
      choice: { kind: "fints", name: blz || !term ? "" : q.trim(), blz },
    };
  }
  const pickButton = (e: Entry) => (
    <button type="button" className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-surface-2" onClick={() => setChoice(e.choice)}>
      <span className="inline-flex size-9 shrink-0 items-center justify-center rounded-xl bg-surface-2">
        <e.icon className="size-[18px] text-muted" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium">{e.name}</span>
        <span className="block truncate text-xs text-muted">{e.sub}</span>
      </span>
      {e.beta && <Badge>beta</Badge>}
      <ChevronRight className="size-4 shrink-0 text-faint" />
    </button>
  );
  const none = !methods.fints && !methods.ob && !methods.tr;
  const title = !choice ? "Add a bank" : choice.kind === "tr" ? "Trade Republic" : choice.kind === "ob" ? choice.bank.name : choice.name || "German bank";
  const back = (
    <button type="button" className="-mt-1 mb-3 inline-flex items-center gap-1 text-sm text-muted hover:text-ink" onClick={() => (setChoice(null), setViaFints(false))}>
      <ArrowLeft className="size-4" /> All banks
    </button>
  );

  return (
    <Dialog open={open} onClose={onClose} title={title}>
      {none ? (
        <p className="text-sm text-muted">
          This server can't reach any bank yet. {isAdmin ? "Set up a connection method under “Connection methods” below." : "Ask an admin to set up bank sync."} Until then, import
          statements by file.
        </p>
      ) : !choice ? (
        <div className="space-y-4">
          <div className="flex gap-2">
            {methods.ob && (
              <div className="w-24 shrink-0">
                <Select aria-label="Country" value={country} onChange={(e) => setCountry(e.target.value)}>
                  {OB_COUNTRIES.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </Select>
              </div>
            )}
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
              <Input aria-label="Search banks" className="pl-9" placeholder={methods.fints ? "Bank name or bank code" : "Search, e.g. Revolut"} value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
            </div>
          </div>
          {(banks.isLoading || !!banks.error || entries.length > 0 || !byCode) && (
          <ul
            ref={listRef}
            className="max-h-80 divide-y divide-line/60 overflow-y-auto rounded-2xl border border-line"
            onScroll={(e) => {
              const el = e.currentTarget;
              if (limit < entries.length && el.scrollHeight - el.scrollTop - el.clientHeight < 600) setLimit(limit + BANK_PAGE);
            }}
          >
            {banks.isLoading && (
              <li className="flex justify-center py-6"><Spinner className="size-6" /></li>
            )}
            {banks.error && <li className="p-4"><ErrorNote error={banks.error} /></li>}
            {!banks.isLoading && !entries.length && !byCode && (
              <li className="p-4 text-sm text-muted">No bank by that name in {country}. Some banks (like Revolut) are listed under their home country.</li>
            )}
            {entries.slice(0, limit).map((e) => (
              <li key={e.key}>{pickButton(e)}</li>
            ))}
          </ul>
          )}
          {byCode && <div className="overflow-hidden rounded-2xl border border-dashed border-line">{pickButton(byCode)}</div>}
        </div>
      ) : choice.kind === "tr" ? (
        <>
          {back}
          <TrForm onCreated={onBroker} />
        </>
      ) : choice.kind === "fints" ? (
        <FintsForm key="fints" back={back} name={choice.name} blz={choice.blz} onCreated={onFints} />
      ) : (
        <>
          {back}
          {methods.fints && choice.bank.country === "DE" && (
            <div className="mb-4 grid grid-cols-2 gap-1 rounded-2xl bg-surface-2 p-1 text-sm">
              {[
                { fints: false, label: "Bank's page" },
                { fints: true, label: "Bank code and PIN" },
              ].map((o) => (
                <button
                  key={o.label}
                  type="button"
                  className={cx("h-9 rounded-xl font-medium", viaFints === o.fints ? "bg-surface text-ink shadow-card" : "text-muted hover:text-ink")}
                  onClick={() => setViaFints(o.fints)}
                >
                  {o.label}
                </button>
              ))}
            </div>
          )}
          {viaFints ? (
            <FintsForm key={`fints-${choice.bank.name}`} back={null} name={choice.bank.name} blz="" onCreated={onFints} />
          ) : (
            <ObForm bank={choice.bank} />
          )}
        </>
      )}
    </Dialog>
  );
}

function ObForm({ bank }: { bank: ObBank }) {
  const [business, setBusiness] = useState(false);
  const connect = useMutation({
    mutationFn: () =>
      post<{ url: string }>("/open-banking/connections", {
        aspsp_name: bank.name,
        aspsp_country: bank.country,
        psu_type: business ? "business" : "personal",
        language: lang(),
      }),
    onSuccess: (r) => toBank(r.url),
  });
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">
        You log in and approve read-only access on {bank.name}'s own page, then come back here. Tallied never sees your password. Access lasts up to 180 days; your
        transactions pass through Enable Banking, a licensed open-banking service.
      </p>
      {bank.psu_types.includes("business") && (
        <Field label="Account type">
          <Select value={business ? "business" : "personal"} onChange={(e) => setBusiness(e.target.value === "business")}>
            {bank.psu_types.includes("personal") && <option value="personal">Personal</option>}
            <option value="business">Business</option>
          </Select>
        </Field>
      )}
      <ErrorNote error={connect.error} />
      <Button variant="primary" className="w-full" icon={ExternalLink} loading={connect.isPending} onClick={() => connect.mutate()}>
        Continue to {bank.name}
      </Button>
    </div>
  );
}

function FintsForm({ back, name, blz, onCreated }: { back: ReactNode; name: string; blz: string; onCreated: (c: Conn) => void }) {
  const [step, setStep] = useState<"login" | "mechanism">("login");
  const [f, setF] = useState({ name, blz, server_url: suggestUrl(blz) ?? "", login: "", customer_id: "", pin: "" });
  const [conn, setConn] = useState<Conn | null>(null);
  const [mechs, setMechs] = useState<{ id: string; name: string; decoupled: boolean }[]>([]);
  const [mech, setMech] = useState("");
  const [media, setMedia] = useState<string[]>([]);
  const [medium, setMedium] = useState("");
  const create = useMutation({
    mutationFn: async () => {
      const c = await post<Conn>("/bank-connections", { ...f, name: f.name || `Bank ${f.blz}`, customer_id: f.customer_id || null });
      let m: { id: string; name: string; decoupled: boolean }[];
      try {
        m = await get(`/bank-connections/${c.id}/tan-mechanisms`);
      } catch (e) {
        // The bank refused (wrong login, product not registered yet…): don't leave a broken
        // connection behind for every attempt.
        await del(`/bank-connections/${c.id}`).catch(() => undefined);
        throw e;
      }
      setConn(c);
      setMechs(m);
      setMech(m.find((x) => x.decoupled)?.id ?? m[0]?.id ?? "");
      setStep("mechanism");
    },
  });
  const choose = useMutation({
    mutationFn: async () => {
      let c = await patch<Conn>(`/bank-connections/${conn!.id}`, { tan_mechanism: mech, ...(medium ? { tan_medium: medium } : {}) });
      if (!medium) {
        const m = await get<string[]>(`/bank-connections/${conn!.id}/tan-media`);
        if (m.length > 1) {
          setMedia(m);
          setMedium(m[0]);
          return;
        }
        if (m.length === 1) c = await patch<Conn>(`/bank-connections/${conn!.id}`, { tan_medium: m[0] });
      }
      onCreated(c);
    },
  });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  return step === "login" ? (
    <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), create.mutate())}>
      {back}
      <Field label="Name"><Input value={f.name} onChange={set("name")} placeholder="My bank" /></Field>
      <div className="grid grid-cols-[1fr_2fr] gap-3">
        <Field label="Bank code (BLZ)"><Input required inputMode="numeric" pattern="\d{8}" value={f.blz} onChange={set("blz")} /></Field>
        <Field label="FinTS server URL"><Input required type="url" value={f.server_url} onChange={set("server_url")} placeholder="https://…" /></Field>
      </div>
      {suggestUrl(f.blz) && f.server_url !== suggestUrl(f.blz) ? (
        <p className="-mt-2 text-xs text-muted">
          Volksbanks and Raiffeisenbanks almost all use{" "}
          <button type="button" className="font-mono text-accent hover:underline" onClick={() => setF((x) => ({ ...x, server_url: suggestUrl(x.blz)! }))}>
            {suggestUrl(f.blz)}
          </button>
          . Tap to use it.
        </p>
      ) : (
        <p className="-mt-2 text-xs text-faint">Your bank publishes its FinTS URL, usually under “HBCI/FinTS” in online-banking help. The FinTS guide in the docs lists where to look.</p>
      )}
      <Field label="Login name / VR-NetKey / user ID"><Input required autoComplete="username" value={f.login} onChange={set("login")} /></Field>
      <Field label="Customer ID" hint="Only if your bank uses a separate one."><Input value={f.customer_id} onChange={set("customer_id")} /></Field>
      <Field label="Online-banking PIN" hint="Stored encrypted on this server."><Input required type="password" autoComplete="current-password" value={f.pin} onChange={set("pin")} /></Field>
      <ErrorNote error={create.error} />
      <Button variant="primary" className="w-full" type="submit" loading={create.isPending}>Continue</Button>
    </form>
  ) : (
    <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), choose.mutate())}>
      <p className="text-sm text-muted">How do you approve banking requests?</p>
      <div className="space-y-2">
        {mechs.map((m) => (
          <label key={m.id} className={cx("flex cursor-pointer items-center gap-3 rounded-2xl border p-3", mech === m.id ? "border-accent bg-accent-soft" : "border-line")}>
            <input type="radio" name="mech" className="accent-[var(--accent)]" checked={mech === m.id} onChange={() => setMech(m.id)} />
            <Smartphone className="size-4 text-muted" />
            <span className="flex-1 text-sm">{m.name}</span>
            {m.decoupled && <Badge tone="accent">in app</Badge>}
          </label>
        ))}
      </div>
      {media.length > 1 && (
        <Field label="Device"><Select value={medium} onChange={(e) => setMedium(e.target.value)}>{media.map((m) => <option key={m}>{m}</option>)}</Select></Field>
      )}
      <ErrorNote error={choose.error} />
      <Button variant="primary" className="w-full" type="submit" loading={choose.isPending}>Continue to first sync</Button>
    </form>
  );
}

function SyncDialog({ conn, onClose }: { conn: Conn | null; onClose: () => void }) {
  const [state, setState] = useState<{ phase: "idle" | "running" | "tan" | "done" | "error"; challenge?: Challenge; result?: SyncOk; error?: unknown }>({ phase: "idle" });
  const [tan, setTan] = useState("");
  const [history, setHistory] = useState("");
  const poll = useRef<number | null>(null);
  const refresh = useLedgerRefresh();
  const stop = () => {
    if (poll.current) window.clearTimeout(poll.current);
    poll.current = null;
  };
  useEffect(() => {
    if (conn) setState({ phase: "idle" });
    return stop;
  }, [conn]);

  const handle = (r: Challenge | SyncOk) => {
    if (r.status === "ok") {
      stop();
      refresh();
      setState({ phase: "done", result: r });
    } else {
      setState({ phase: "tan", challenge: r });
      if (r.decoupled) poll.current = window.setTimeout(() => send(r.token, ""), 3000);
    }
  };
  const fail = (e: unknown) => {
    stop();
    setState({ phase: "error", error: e });
  };
  const start = () => {
    setState({ phase: "running" });
    post<Challenge | SyncOk>(`/bank-connections/${conn!.id}/sync`, history ? { history_days: Number(history) } : {}).then(handle, fail);
  };
  const send = (token: string, value: string) => post<Challenge | SyncOk>(`/bank-connections/${conn!.id}/tan`, { token, tan: value }).then(handle, fail);
  const close = () => {
    stop();
    if (state.phase === "tan" && conn) del(`/bank-connections/${conn.id}/tan`).catch(() => {});
    onClose();
  };

  return (
    <Dialog open={!!conn} onClose={close} title={conn ? `Sync ${conn.name}` : "Sync"}>
      {state.phase === "idle" && (
        <div className="space-y-4">
          <p className="text-sm text-muted">Tallied fetches new transactions since the last sync{conn?.last_success_at ? "" : " (the first time: as much history as your bank provides)"}.</p>
          <Field label="Fetch history" hint="Older history may need an extra approval.">
            <Select value={history} onChange={(e) => setHistory(e.target.value)}>
              <option value="">Since last sync</option>
              <option value="90">Last 90 days</option>
              <option value="365">Last year</option>
              <option value="3650">Everything available</option>
            </Select>
          </Field>
          <Button variant="primary" className="w-full" onClick={start}>Start sync</Button>
        </div>
      )}
      {state.phase === "running" && (
        <div className="flex flex-col items-center gap-3 py-8 text-sm text-muted"><Spinner className="size-8" /> Talking to your bank…</div>
      )}
      {state.phase === "tan" && state.challenge && (
        <div className="space-y-4 text-center">
          <Smartphone className="mx-auto size-10 text-accent" />
          <p className="text-sm">{state.challenge.challenge}</p>
          {state.challenge.image && <img src={state.challenge.image} alt="TAN challenge" className="mx-auto max-w-[220px] rounded-xl bg-white p-2" />}
          {state.challenge.decoupled ? (
            <p className="flex items-center justify-center gap-2 text-xs text-muted"><Spinner className="size-4" /> Waiting for your approval…</p>
          ) : (
            <form className="flex gap-2" onSubmit={(e) => (e.preventDefault(), setState((s) => ({ ...s, phase: "running" })), send(state.challenge!.token, tan))}>
              <Input autoFocus inputMode="numeric" autoComplete="one-time-code" value={tan} onChange={(e) => setTan(e.target.value)} placeholder="TAN" />
              <Button variant="primary" type="submit">Send</Button>
            </form>
          )}
        </div>
      )}
      {state.phase === "done" && state.result && (
        <div className="space-y-4">
          <p className="font-display text-3xl">{state.result.stats.created} new transactions</p>
          <ul className="divide-y divide-line rounded-2xl border border-line">
            {state.result.accounts.map((a) => (
              <li key={a.name} className="flex items-center justify-between px-4 py-2.5 text-sm">
                <span>{a.name} {a.created && <Badge tone="accent">new</Badge>}</span>
                <span className="text-muted">{a.imported} new {a.in_sync ? "· balance matches" : "· balance differs"}</span>
              </li>
            ))}
          </ul>
          <Button className="w-full" onClick={close}>Done</Button>
        </div>
      )}
      {state.phase === "error" && (
        <div className="space-y-4">
          <ErrorNote error={state.error instanceof ApiError ? state.error.message : state.error} />
          <Button className="w-full" onClick={() => setState({ phase: "idle" })}>Try again</Button>
        </div>
      )}
    </Dialog>
  );
}

// --- Trade Republic (pytr) -----------------------------------------------------------------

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

function TrForm({ onCreated }: { onCreated: (c: Broker) => void }) {
  const [f, setF] = useState({ name: "Trade Republic", phone: "", pin: "" });
  const create = useMutation({
    mutationFn: () => post<Broker>("/broker-connections", { ...f, phone: f.phone.replace(/[\s/-]/g, "").replace(/^00/, "+").replace(/^0/, "+49") }),
    onSuccess: (c) => (setF((x) => ({ ...x, pin: "" })), onCreated(c)),
  });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  return (
    <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), create.mutate())}>
      <p className="text-sm text-muted">
        Tallied logs in like Trade Republic's web app, through the open-source client pytr. Trade Republic doesn't offer this officially, so it can stop working when
        they change something. Buys, sells and savings plans are booked as transfers to a depot account.
      </p>
      <Field label="Phone number" hint="The one you log in with, e.g. +49 151 23456789.">
        <Input required type="tel" autoComplete="tel" value={f.phone} onChange={set("phone")} placeholder="+49…" />
      </Field>
      <Field label="PIN" hint="Your 4-digit Trade Republic PIN. Stored encrypted.">
        <Input required type="password" inputMode="numeric" pattern="\d{4}" maxLength={4} autoComplete="current-password" value={f.pin} onChange={set("pin")} />
      </Field>
      <ErrorNote error={create.error} />
      <Button variant="primary" className="w-full" type="submit" loading={create.isPending}>Continue to login</Button>
    </form>
  );
}

function BrokerSyncDialog({ conn, onClose }: { conn: Broker | null; onClose: () => void }) {
  const [state, setState] = useState<{ phase: "idle" | "running" | "login" | "done" | "error"; login?: BrokerLogin; result?: SyncOk; error?: unknown }>({ phase: "idle" });
  const [code, setCode] = useState("");
  const [history, setHistory] = useState("");
  const poll = useRef<number | null>(null);
  const refresh = useLedgerRefresh();
  const stop = () => {
    if (poll.current) window.clearTimeout(poll.current);
    poll.current = null;
  };
  useEffect(() => {
    if (conn) setState({ phase: "idle" });
    return stop;
  }, [conn]);

  const handle = (r: BrokerLogin | SyncOk) => {
    if (r.status === "ok") {
      stop();
      refresh();
      setState({ phase: "done", result: r });
    } else {
      setState({ phase: "login", login: r });
      if (!r.needs_code) poll.current = window.setTimeout(() => send(r.token, ""), 3000);
    }
  };
  const fail = (e: unknown) => {
    stop();
    setState({ phase: "error", error: e });
  };
  const start = () => {
    setState({ phase: "running" });
    post<BrokerLogin | SyncOk>(`/broker-connections/${conn!.id}/sync`, history ? { history_days: Number(history) } : {}).then(handle, fail);
  };
  const send = (token: string, value: string) =>
    post<BrokerLogin | SyncOk>(`/broker-connections/${conn!.id}/login`, { token, code: value }).then(handle, fail);
  const close = () => {
    stop();
    if (state.phase === "login" && conn) del(`/broker-connections/${conn.id}/login`).catch(() => {});
    onClose();
  };

  return (
    <Dialog open={!!conn} onClose={close} title={conn ? `Sync ${conn.name}` : "Sync"}>
      {state.phase === "idle" && (
        <div className="space-y-4">
          <p className="text-sm text-muted">
            Tallied reads your timeline since the last sync{conn?.last_success_at ? "" : " (the first time: all of it)"} and your depot's current positions.
          </p>
          {conn?.last_success_at && (
            <Field label="Read again">
              <Select value={history} onChange={(e) => setHistory(e.target.value)}>
                <option value="">Since last sync</option>
                <option value="90">Last 90 days</option>
                <option value="3650">Everything</option>
              </Select>
            </Field>
          )}
          <Button variant="primary" className="w-full" onClick={start}>Start sync</Button>
        </div>
      )}
      {state.phase === "running" && (
        <div className="flex flex-col items-center gap-3 py-8 text-sm text-muted"><Spinner className="size-8" /> Reading from Trade Republic… the first time can take a few minutes.</div>
      )}
      {state.phase === "login" && state.login && (
        <div className="space-y-4 text-center">
          <Smartphone className="mx-auto size-10 text-accent" />
          <p className="text-sm">{state.login.challenge}</p>
          {state.login.needs_code ? (
            <form className="flex gap-2" onSubmit={(e) => (e.preventDefault(), setState((s) => ({ ...s, phase: "running" })), send(state.login!.token, code))}>
              <Input autoFocus inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} placeholder="Code" />
              <Button variant="primary" type="submit">Send</Button>
            </form>
          ) : (
            <p className="flex items-center justify-center gap-2 text-xs text-muted"><Spinner className="size-4" /> Waiting for your confirmation…</p>
          )}
        </div>
      )}
      {state.phase === "done" && state.result && (
        <div className="space-y-4">
          <p className="font-display text-3xl">{state.result.stats.created ?? 0} new transactions</p>
          <ul className="divide-y divide-line rounded-2xl border border-line">
            {state.result.accounts.map((a) => (
              <li key={a.name} className="flex items-center justify-between px-4 py-2.5 text-sm">
                <span>{a.name} {a.created && <Badge tone="accent">new</Badge>}</span>
                <span className="text-muted">
                  {a.holdings !== undefined ? `${a.holdings} positions` : `${a.imported} new ${a.in_sync ? "· balance matches" : "· balance differs"}`}
                </span>
              </li>
            ))}
          </ul>
          <Button className="w-full" onClick={close}>Done</Button>
        </div>
      )}
      {state.phase === "error" && (
        <div className="space-y-4">
          <ErrorNote error={state.error instanceof ApiError ? state.error.message : state.error} />
          <Button className="w-full" onClick={() => setState({ phase: "idle" })}>Try again</Button>
        </div>
      )}
    </Dialog>
  );
}

// --- open banking (Enable Banking) ---------------------------------------------------------------

type ObApp = {
  set: boolean;
  app_id: string | null;
  redirect_url: string;
  libraries: boolean;
  name?: string;
  environment?: string;
  active?: boolean;
  redirect_registered?: boolean;
  error?: string;
};
type ObAccount = { key: string; name: string | null; iban_last4: string | null; currency: string; account_id: number | null; ignored: boolean };
type ObConn = {
  id: number;
  name: string;
  aspsp_name: string;
  aspsp_country: string;
  has_session: boolean;
  valid_until: string | null;
  status: "new" | "ok" | "error" | "auth_required";
  status_message: string | null;
  last_success_at: string | null;
  accounts: ObAccount[];
  enabled: boolean;
};
type ObBank = { name: string; country: string; logo: string | null; beta: boolean; psu_types: string[] };

const OB_COUNTRIES = ["DE", "AT", "BE", "BG", "CY", "CZ", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE", "IS", "IT", "LI", "LT", "LU", "LV", "MT", "NL", "NO", "PL", "PT", "RO", "SE", "SI", "SK", "GB"];

const toBank = (url: string) => {
  window.location.href = url;
};
const lang = () => navigator.language.slice(0, 2).toLowerCase();

function ObAppDialog({ open, app, onClose }: { open: boolean; app: ObApp | undefined; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [appId, setAppId] = useState("");
  const [key, setKey] = useState<string | null>(null);
  useEffect(() => {
    if (open) (setAppId(app?.app_id ?? ""), setKey(null));
  }, [open, app?.app_id]);
  const save = useMutation({
    mutationFn: (body: { app_id: string; private_key?: string }) => put<ObApp>("/open-banking/app", body),
    onSuccess: (data) => {
      qc.setQueryData(["open-banking-app"], data);
      onClose();
    },
  });
  const pick = (file: File | undefined) => {
    if (!file) return;
    // Enable Banking names the downloaded key after the application ID.
    const stem = file.name.replace(/\.pem$/i, "");
    if (/^[0-9a-f-]{36}$/i.test(stem)) setAppId(stem);
    file.text().then(setKey);
  };
  return (
    <Dialog open={open} onClose={onClose} title="Enable Banking application">
      <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), save.mutate({ app_id: appId, ...(key ? { private_key: key } : {}) }))}>
        <ol className="list-decimal space-y-1 pl-5 text-sm text-muted">
          <li>Sign up at enablebanking.com and register an application (production) in the control panel.</li>
          <li>
            Add this redirect URL:
            <span className="mt-1 flex items-center gap-2">
              <code className="min-w-0 break-all rounded-lg bg-surface-2 px-2 py-1 text-xs text-ink">{app?.redirect_url}</code>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                icon={Copy}
                aria-label="Copy redirect URL"
                onClick={() => navigator.clipboard.writeText(app?.redirect_url ?? "").then(() => toast.ok("Copied"))}
              />
            </span>
          </li>
          <li>Link your own accounts there (“Activate by linking accounts”): that's the free restricted mode.</li>
          <li>Choose the key file your browser downloaded (named after the application ID).</li>
        </ol>
        <Field label="Private key file" hint={app?.set ? "Leave empty to keep the stored key." : "Stored encrypted; never shown again."}>
          <Input type="file" accept=".pem,.key,application/x-pem-file" onChange={(e) => pick(e.target.files?.[0])} />
        </Field>
        <Field label="Application ID">
          <Input required autoComplete="off" spellCheck={false} className="font-mono" value={appId} onChange={(e) => setAppId(e.target.value)} placeholder="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee" />
        </Field>
        <ErrorNote error={save.error} />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" variant="primary" loading={save.isPending} disabled={!app?.set && !key}>Save</Button>
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          {app?.set && (
            <Button type="button" variant="ghost" className="ml-auto" onClick={() => confirm("Remove the application? Connected banks stop syncing.") && save.mutate({ app_id: "" })}>
              Remove
            </Button>
          )}
        </div>
      </form>
    </Dialog>
  );
}

function ObSyncDialog({ conn, autoStart, onClose }: { conn: ObConn | null; autoStart: boolean; onClose: () => void }) {
  const [state, setState] = useState<{ phase: "idle" | "running" | "done" | "error"; result?: SyncOk; error?: unknown }>({ phase: "idle" });
  const [history, setHistory] = useState("");
  const refresh = useLedgerRefresh();
  const start = (c: ObConn) => {
    setState({ phase: "running" });
    post<SyncOk>(`/open-banking/connections/${c.id}/sync`, history ? { history_days: Number(history) } : {}).then(
      (r) => (refresh(), setState({ phase: "done", result: r })),
      (e) => setState({ phase: "error", error: e }),
    );
  };
  const started = useRef<ObConn | null>(null);
  useEffect(() => {
    if (!conn || started.current === conn) return;
    started.current = conn;
    setState({ phase: "idle" });
    if (autoStart) start(conn);
  });
  return (
    <Dialog open={!!conn} onClose={() => ((started.current = null), onClose())} title={conn ? `Sync ${conn.name}` : "Sync"}>
      {state.phase === "idle" && conn && (
        <div className="space-y-4">
          <p className="text-sm text-muted">
            Tallied reads your transactions since the last sync{conn.last_success_at ? "" : " (the first time: as far back as the bank allows)"} and the balances.
          </p>
          {conn.last_success_at && (
            <Field label="Read again">
              <Select value={history} onChange={(e) => setHistory(e.target.value)}>
                <option value="">Since last sync</option>
                <option value="90">Last 90 days</option>
                <option value="730">Last 2 years</option>
              </Select>
            </Field>
          )}
          <Button variant="primary" className="w-full" onClick={() => start(conn)}>Start sync</Button>
        </div>
      )}
      {state.phase === "running" && (
        <div className="flex flex-col items-center gap-3 py-8 text-sm text-muted">
          <Spinner className="size-8" /> Reading from {conn?.aspsp_name}… the first time can take a minute.
        </div>
      )}
      {state.phase === "done" && state.result && (
        <div className="space-y-4">
          <p className="font-display text-3xl">{state.result.stats.created ?? 0} new transactions</p>
          <ul className="divide-y divide-line rounded-2xl border border-line">
            {state.result.accounts.map((x) => (
              <li key={x.name} className="flex items-center justify-between px-4 py-2.5 text-sm">
                <span>
                  {x.name} {x.created && <Badge tone="accent">new</Badge>}
                </span>
                <span className="text-muted">
                  {x.imported} new {x.bank_balance === null ? "" : x.in_sync ? "· balance matches" : "· balance differs"}
                </span>
              </li>
            ))}
          </ul>
          <Button className="w-full" onClick={() => ((started.current = null), onClose())}>Done</Button>
        </div>
      )}
      {state.phase === "error" && (
        <div className="space-y-4">
          <ErrorNote error={state.error instanceof ApiError ? state.error.message : state.error} />
          <Button className="w-full" onClick={() => setState({ phase: "idle" })}>Try again</Button>
        </div>
      )}
    </Dialog>
  );
}

// --- notifications -----------------------------------------------------------------------------

type Channel = { id: number; kind: "ntfy" | "webhook"; name: string; config: Record<string, string>; events: string[]; enabled: boolean };

function Notifications() {
  const { data: meta } = useMeta();
  const channels = useQuery({ queryKey: ["channels"], queryFn: () => get<Channel[]>("/channels") });
  const [editing, setEditing] = useState<Partial<Channel> | null>(null);
  const qc = useQueryClient();
  const toast = useToast();
  const test = useMutation({ mutationFn: (id: number) => post(`/channels/${id}/test`), onSuccess: () => toast.ok("Test sent"), onError: toast.error });
  const save = useMutation({
    mutationFn: (c: Partial<Channel>) => (c.id ? put(`/channels/${c.id}`, c) : post("/channels", c)),
    onSuccess: () => (qc.invalidateQueries({ queryKey: ["channels"] }), setEditing(null), toast.ok("Saved")),
  });
  const remove = useMutation({ mutationFn: (id: number) => del(`/channels/${id}`), onSuccess: () => (qc.invalidateQueries({ queryKey: ["channels"] }), setEditing(null)) });
  return (
    <>
      <Card>
        <CardHeader
          title="Push notifications"
          subtitle="Send alerts to your phone with ntfy, or to any webhook."
          action={<Button size="sm" variant="primary" icon={Plus} onClick={() => setEditing({ kind: "ntfy", name: "Phone", config: { url: "" }, events: [], enabled: true })}>Add channel</Button>}
        />
        {!channels.data?.length && <p className="px-5 pb-5 text-sm text-muted">No channels yet. You'll still see everything under the bell.</p>}
        <ul className="divide-y divide-line/60 pb-2">
          {channels.data?.map((c) => (
            <li key={c.id} className="flex items-center gap-3 px-5 py-3">
              <Bell className="size-4 text-muted" />
              <button className="min-w-0 flex-1 text-left" onClick={() => setEditing(c)}>
                <span className="block text-sm font-medium">{c.name}</span>
                <span className="block truncate text-xs text-muted">{c.kind} · {c.events.length ? `${c.events.length} event types` : "all events"}</span>
              </button>
              <Button size="sm" onClick={() => test.mutate(c.id)} loading={test.isPending && test.variables === c.id}>Test</Button>
            </li>
          ))}
        </ul>
      </Card>
      <Dialog open={!!editing} onClose={() => setEditing(null)} title={editing?.id ? "Edit channel" : "New channel"}>
        {editing && (
          <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), save.mutate(editing))}>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Type">
                <Select value={editing.kind} onChange={(e) => setEditing({ ...editing, kind: e.target.value as Channel["kind"] })}>
                  <option value="ntfy">ntfy</option>
                  <option value="webhook">Webhook</option>
                </Select>
              </Field>
              <Field label="Name"><Input required value={editing.name ?? ""} onChange={(e) => setEditing({ ...editing, name: e.target.value })} /></Field>
            </div>
            <Field label={editing.kind === "ntfy" ? "Topic URL" : "Webhook URL"} hint={editing.kind === "ntfy" ? "e.g. https://ntfy.example.org/my-money-topic" : "Receives JSON; signed with X-Tallied-Signature if a secret is set."}>
              <Input required type="url" value={editing.config?.url ?? ""} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, url: e.target.value } })} />
            </Field>
            {editing.kind === "ntfy" ? (
              <Field label="Access token" hint="Optional, for protected topics."><Input type="password" value={editing.config?.token ?? ""} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, token: e.target.value } })} /></Field>
            ) : (
              <Field label="Signing secret"><Input type="password" value={editing.config?.secret ?? ""} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, secret: e.target.value } })} /></Field>
            )}
            <div>
              <span className="mb-1.5 block text-[13px] font-medium text-muted">Send</span>
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(meta?.event_types ?? {}).map(([k, label]) => {
                  const on = editing.events?.includes(k);
                  return (
                    <button type="button" key={k} onClick={() => setEditing({ ...editing, events: on ? editing.events!.filter((x) => x !== k) : [...(editing.events ?? []), k] })} className={cx("rounded-full border px-2.5 py-1 text-xs", on ? "border-accent bg-accent-soft text-accent" : "border-line text-muted")}>
                      {label}
                    </button>
                  );
                })}
              </div>
              <p className="mt-1 text-xs text-faint">None selected means everything.</p>
            </div>
            <label className="flex items-center gap-2 text-sm"><Toggle checked={!!editing.enabled} onChange={(v) => setEditing({ ...editing, enabled: v })} /> Enabled</label>
            <ErrorNote error={save.error} />
            <div className="flex gap-2">
              {editing.id && <Button type="button" variant="danger" icon={Trash2} onClick={() => remove.mutate(editing.id!)}>Delete</Button>}
              <Button variant="primary" className="flex-1" type="submit" loading={save.isPending}>Save</Button>
            </div>
          </form>
        )}
      </Dialog>
    </>
  );
}

// --- tokens ------------------------------------------------------------------------------------

type Token = { id: number; name: string; prefix: string; scopes: string[]; created_at: string; last_used_at: string | null };

type UserRow = { id: number; username: string; name: string; is_admin: boolean; has_password: boolean; created_at: string; last_seen: string | null };

/** Admins: the accounts on this Tallied. */
function UsersAdmin({ meId }: { meId: number }) {
  const users = useQuery({ queryKey: ["users"], queryFn: () => get<UserRow[]>("/users") });
  const qc = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<UserRow | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["users"] });
  const remove = useMutation({
    mutationFn: (id: number) => del(`/users/${id}`),
    onSuccess: () => (refresh(), toast.ok("User deleted")),
    onError: (e) => toast.error(e),
  });
  return (
    <Card>
      <CardHeader
        title="Users"
        subtitle="Everyone has their own, separate finances. Admins can manage users, the FinTS product ID and this list."
        action={<Button size="sm" variant="primary" icon={Plus} onClick={() => setAdding(true)}>Add user</Button>}
      />
      <ul className="divide-y divide-line/60 pb-2">
        {users.data?.map((u) => (
          <li key={u.id} className="flex flex-wrap items-center gap-3 px-5 py-3">
            <UserIcon className="size-4 text-muted" />
            <span className="min-w-0 flex-1">
              <span className="flex items-center gap-2 text-sm font-medium">
                {u.username}
                {u.name && <span className="font-normal text-muted">{u.name}</span>}
                {u.is_admin && <Badge tone="pos">admin</Badge>}
                {u.id === meId && <Badge>you</Badge>}
                {!u.has_password && <Badge tone="warn">no password</Badge>}
              </span>
              <span className="block text-xs text-muted">
                created {date(u.created_at)} · {u.last_seen ? `last signed in ${timeAgo(u.last_seen)}` : "never signed in"}
              </span>
            </span>
            <Button size="sm" variant="ghost" icon={Pencil} onClick={() => setEditing(u)}>Edit</Button>
            {u.id !== meId && (
              <Button
                size="sm"
                variant="ghost"
                icon={Trash2}
                aria-label={`Delete ${u.username}`}
                loading={remove.isPending && remove.variables === u.id}
                onClick={() => confirm(`Delete ${u.username} and all their data? This can't be undone.`) && remove.mutate(u.id)}
              />
            )}
          </li>
        ))}
      </ul>
      <UserDialog open={adding} onClose={() => setAdding(false)} onDone={refresh} />
      {editing && <UserDialog user={editing} self={editing.id === meId} open onClose={() => setEditing(null)} onDone={refresh} />}
    </Card>
  );
}

function UserDialog({ user, self, open, onClose, onDone }: { user?: UserRow; self?: boolean; open: boolean; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [f, setF] = useState({ username: user?.username ?? "", name: user?.name ?? "", password: "", is_admin: user?.is_admin ?? false });
  useEffect(() => {
    if (open) setF({ username: user?.username ?? "", name: user?.name ?? "", password: "", is_admin: user?.is_admin ?? false });
  }, [open, user]);
  const save = useMutation({
    mutationFn: () =>
      user
        ? patch(`/users/${user.id}`, { username: f.username, name: f.name, is_admin: f.is_admin, ...(f.password ? { password: f.password } : {}) })
        : post("/users", f),
    onSuccess: () => (onDone(), toast.ok(user ? "Saved" : "User added"), onClose()),
  });
  return (
    <Dialog open={open} onClose={onClose} title={user ? `Edit ${user.username}` : "Add user"}>
      <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), save.mutate())}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Username"><Input required autoComplete="off" autoCapitalize="none" spellCheck={false} value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} /></Field>
          <Field label="Name"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        </div>
        <Field label={user ? "New password" : "Password"} hint={user ? (self ? "Empty: keep it." : "Empty: keep it. Setting one signs them out everywhere.") : "At least 10 characters. They can change it under Settings → Profile."}>
          <Input type="password" autoComplete="new-password" required={!user} minLength={10} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={f.is_admin} onChange={(e) => setF({ ...f, is_admin: e.target.checked })} />
          Admin (manages users and the FinTS product ID)
        </label>
        <ErrorNote error={save.error} />
        <Button variant="primary" type="submit" className="w-full" loading={save.isPending}>{user ? "Save" : "Add user"}</Button>
      </form>
    </Dialog>
  );
}

type Assistants = {
  url: string | null;
  connected: { id: number; name: string; host: string; scopes: string[]; created_at: string; last_used_at: string | null }[];
};

function ConnectedAssistants() {
  const list = useQuery({ queryKey: ["assistants"], queryFn: () => get<Assistants>("/oauth/assistants") });
  const qc = useQueryClient();
  const toast = useToast();
  const disconnect = useMutation({ mutationFn: (id: number) => del(`/oauth/assistants/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["assistants"] }) });
  const url = list.data?.url;
  if (!url && !list.data?.connected.length) return null;
  return (
    <Card>
      <CardHeader title="Connected assistants" subtitle="Add this address in your assistant (as a custom connector or MCP server), then sign in and choose what it may do." />
      {url && (
        <div className="flex gap-2 px-5 pb-4">
          <Input readOnly aria-label="MCP server address" value={url} className="font-mono text-xs" onFocus={(e) => e.target.select()} />
          <Button icon={Copy} onClick={() => navigator.clipboard.writeText(url).then(() => toast.ok("Copied"))}>Copy</Button>
        </div>
      )}
      {!list.data?.connected.length && <p className="px-5 pb-5 text-sm text-muted">None connected.</p>}
      <ErrorNote error={disconnect.error} />
      <ul className="divide-y divide-line/60 pb-2">
        {list.data?.connected.map((a) => (
          <li key={a.id} className="flex items-center gap-3 px-5 py-3">
            <Bot className="size-4 text-muted" />
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium">{a.name} <span className="font-mono text-xs text-faint">{a.host}</span></span>
              <span className="block text-xs text-muted">{a.scopes.join(", ")} · {a.last_used_at ? `used ${timeAgo(a.last_used_at)}` : "never used"}</span>
            </span>
            <Button size="sm" variant="danger" onClick={() => confirm(`Disconnect ${a.name}?`) && disconnect.mutate(a.id)}>Disconnect</Button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Tokens() {
  const { data: meta } = useMeta();
  const tokens = useQuery({ queryKey: ["tokens"], queryFn: () => get<Token[]>("/auth/tokens") });
  const qc = useQueryClient();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["read"]);
  const [created, setCreated] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () => post<{ token: string }>("/auth/tokens", { name, scopes }),
    onSuccess: (r) => (setCreated(r.token), qc.invalidateQueries({ queryKey: ["tokens"] })),
  });
  const revoke = useMutation({ mutationFn: (id: number) => del(`/auth/tokens/${id}`), onSuccess: () => qc.invalidateQueries({ queryKey: ["tokens"] }) });
  return (
    <>
      <ConnectedAssistants />
      <Card>
        <CardHeader
          title="API tokens"
          subtitle="For scripts and local AI assistants (MCP). Each token only gets the permissions you tick."
          action={<Button size="sm" variant="primary" icon={Plus} onClick={() => (setCreating(true), setCreated(null), setName(""), setScopes(["read"]))}>New token</Button>}
        />
        {!tokens.data?.length && <p className="px-5 pb-5 text-sm text-muted">No tokens.</p>}
        <ul className="divide-y divide-line/60 pb-2">
          {tokens.data?.map((t) => (
            <li key={t.id} className="flex items-center gap-3 px-5 py-3">
              <KeyRound className="size-4 text-muted" />
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-medium">{t.name} <span className="font-mono text-xs text-faint">{t.prefix}…</span></span>
                <span className="block text-xs text-muted">{t.scopes.join(", ")} · {t.last_used_at ? `used ${timeAgo(t.last_used_at)}` : "never used"}</span>
              </span>
              <Button size="sm" variant="danger" onClick={() => confirm(`Revoke ${t.name}?`) && revoke.mutate(t.id)}>Revoke</Button>
            </li>
          ))}
        </ul>
      </Card>
      <Card className="flex gap-4 p-5 text-sm text-muted">
        <Bot className="size-6 shrink-0 text-accent" />
        <div className="min-w-0">
          <p>Connect an assistant on your own computer with a token:</p>
          <pre className="mt-2 overflow-x-auto rounded-xl bg-surface-2 p-3 font-mono text-xs text-ink">tallied mcp --url {location.origin} --token-file token.txt</pre>
          <p className="mt-2">Give it <code>read</code> to answer questions, plus <code>write:annotations</code> to let it categorise and tag. It never overrides what you set by hand.</p>
        </div>
      </Card>
      <Dialog open={creating} onClose={() => setCreating(false)} title={created ? "Your token" : "New token"}>
        {created ? (
          <div className="space-y-4">
            <p className="text-sm text-muted">Copy it now; it won't be shown again.</p>
            <div className="flex gap-2">
              <Input readOnly value={created} className="font-mono text-xs" onFocus={(e) => e.target.select()} />
              <Button icon={Copy} onClick={() => navigator.clipboard.writeText(created).then(() => toast.ok("Copied"))}>Copy</Button>
            </div>
            <Button className="w-full" onClick={() => setCreating(false)}>Done</Button>
          </div>
        ) : (
          <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), create.mutate())}>
            <Field label="Name"><Input required autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="My assistant" /></Field>
            <div className="space-y-2">
              {Object.entries(meta?.scopes ?? {}).map(([k, label]) => (
                <label key={k} className="flex items-start gap-3 rounded-xl border border-line p-3 text-sm">
                  <input type="checkbox" className="mt-0.5 accent-[var(--accent)]" checked={scopes.includes(k)} onChange={(e) => setScopes(e.target.checked ? [...scopes, k] : scopes.filter((s) => s !== k))} />
                  <span><span className="font-mono text-xs">{k}</span><span className="block text-muted">{label}</span></span>
                </label>
              ))}
            </div>
            <ErrorNote error={create.error} />
            <Button variant="primary" className="w-full" type="submit" loading={create.isPending}>Create token</Button>
          </form>
        )}
      </Dialog>
    </>
  );
}

// --- audit -------------------------------------------------------------------------------------

const VERB: Record<string, string> = { create: "created", update: "updated", delete: "deleted", import: "imported", undo_import: "undid import", merge: "merged" };

type AuditItem = { id: number; actor: string; action: string; object_type: string; object_id: number | null; after: Record<string, unknown> | null; created_at: string };

function Audit() {
  const log = useQuery({ queryKey: ["audit"], queryFn: () => get<AuditItem[]>("/audit", { limit: 200 }) });
  return (
    <Card>
      <CardHeader title="Activity log" subtitle="Every change, by you, your rules, and your tokens." />
      <ul className="divide-y divide-line/60 pb-2">
        {log.data?.map((e) => (
          <li key={e.id} className="flex items-start gap-3 px-5 py-2.5 text-sm">
            <span className="w-28 shrink-0 text-xs text-faint" title={e.created_at}>{relDays(e.created_at.slice(0, 10))}</span>
            <span className="min-w-0 flex-1">
              <span className="font-medium">{e.actor === "user" ? "You" : e.actor.replace("token:", "")}</span>{" "}
              <span className="text-muted">{VERB[e.action] ?? e.action} {e.object_type.replace("_", " ")}{e.object_id ? ` #${e.object_id}` : ""}</span>
              {e.after && <span className="block truncate font-mono text-[11px] text-faint">{JSON.stringify(e.after)}</span>}
            </span>
            <span className="shrink-0 text-xs text-faint">{date(e.created_at)}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}
