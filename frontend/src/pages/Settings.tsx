import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell,
  Bot,
  Building2,
  Copy,
  Download,
  History,
  ExternalLink,
  KeyRound,
  Landmark,
  Pencil,
  Plus,
  RefreshCw,
  ShieldCheck,
  Smartphone,
  Trash2,
  User as UserIcon,
  Users,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { NavLink, useParams, useSearchParams } from "react-router";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, Dialog, Empty, ErrorNote, Field, Input, PageHeader, Select, Spinner, Toggle } from "@/components/ui";
import { ApiError, del, get, patch, post, put } from "@/lib/api";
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
  const section = useParams().section ?? "";
  const { data: me } = useMe();
  return (
    <div>
      <PageHeader title="Settings" />
      <div className="grid gap-6 lg:grid-cols-[220px_1fr]">
        <nav className="-mx-1 flex gap-1 overflow-x-auto lg:mx-0 lg:flex-col">
          {SECTIONS.filter((s) => !s.admin || me?.is_admin).map((s) => (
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
    mutationFn: () => patch("/auth/me", { name, currency, locale: (numbers || navigator.language).startsWith("de") ? "de" : "en" }),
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
          <Field label="Main currency"><Input value={currency} maxLength={3} onChange={(e) => setCurrency(e.target.value.toUpperCase())} /></Field>
          <Field label="Number format">
            <Select value={numbers} onChange={(e) => setNumbers(e.target.value)}>
              <option value="">Automatic (this browser: {new Intl.NumberFormat(navigator.language, { style: "currency", currency: currency.length === 3 ? currency : "EUR" }).format(1234.56)})</option>
              <option value="de-DE">1.234,56 € (German)</option>
              <option value="en-IE">€1,234.56 (English)</option>
            </Select>
          </Field>
          <div className="sm:col-span-2"><Button variant="primary" type="submit" loading={save.isPending}>Save</Button></div>
        </form>
      </Card>
      <Alerts />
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

// --- banks (FinTS) -----------------------------------------------------------------------------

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

function Banks() {
  const { data: meta } = useMeta();
  const conns = useQuery({ queryKey: ["bank-connections"], queryFn: () => get<Conn[]>("/bank-connections") });
  const [adding, setAdding] = useState(false);
  const [syncing, setSyncing] = useState<Conn | null>(null);
  const toast = useToast();
  const remove = useMutation({
    mutationFn: (id: number) => del(`/bank-connections/${id}`),
    onSuccess: () => (conns.refetch(), toast.ok("Bank connection removed")),
    onError: (e) => toast.error(e),
  });
  if (meta && !meta.fints_enabled) {
    return (
      <>
        <Card>
          <Empty icon={Building2} title="Bank sync isn't set up yet">
            Automatic sync with German banks uses FinTS, which needs a free product registration from the Deutsche Kreditwirtschaft (see the FinTS guide in the
            docs). Enter its ID below. Until then, import statements by file.
          </Empty>
        </Card>
        <ProductId />
        <Brokers />
        <OpenBanking />
      </>
    );
  }
  return (
    <>
      <Card>
        <CardHeader
          title="Bank connections"
          subtitle="Read-only access over FinTS. Tallied can never move money."
          action={<Button size="sm" variant="primary" icon={Plus} onClick={() => setAdding(true)}>Connect a bank</Button>}
        />
        {conns.data?.length === 0 && <p className="px-5 pb-5 text-sm text-muted">No banks connected yet.</p>}
        <ul className="divide-y divide-line/60 pb-2">
          {conns.data?.map((c) => {
            const scaDays = c.sca_valid_until ? Math.round((new Date(c.sca_valid_until).getTime() - Date.now()) / 86400000) : null;
            return (
              <li key={c.id} className="flex flex-wrap items-center gap-3 px-5 py-4">
                <span className="inline-flex size-10 items-center justify-center rounded-xl bg-surface-2"><Building2 className="size-5 text-muted" /></span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2 font-medium">
                    {c.name}
                    {c.status === "ok" && <Badge tone="pos">connected</Badge>}
                    {c.status === "tan_required" && <Badge tone="warn">approval needed</Badge>}
                    {c.status === "error" && <Badge tone="neg">error</Badge>}
                    {c.status === "new" && <Badge>not synced yet</Badge>}
                  </span>
                  <span className="block text-xs text-muted">
                    {c.last_success_at ? <>Last sync {timeAgo(c.last_success_at)}</> : "Never synced"}
                    {scaDays !== null && <> · approval valid {scaDays > 0 ? `for ${scaDays} more days` : "— renew now"}</>}
                  </span>
                  {c.status_message && <span className="mt-1 block text-xs text-neg">{c.status_message}</span>}
                </span>
                <Button size="sm" icon={RefreshCw} onClick={() => setSyncing(c)}>Sync now</Button>
                <Button
                  size="sm"
                  variant="ghost"
                  icon={Trash2}
                  aria-label={`Remove ${c.name}`}
                  title="Remove connection"
                  loading={remove.isPending && remove.variables === c.id}
                  onClick={() => confirm(`Remove the connection to ${c.name}? Its accounts and transactions stay.`) && remove.mutate(c.id)}
                />
              </li>
            );
          })}
        </ul>
      </Card>
      <Card className="flex gap-4 p-5 text-sm text-muted">
        <ShieldCheck className="size-6 shrink-0 text-accent" />
        <p>
          Your PIN is encrypted on this server. Tallied only sends read requests (accounts, balances, statements); payment orders are blocked in code.
          Banks ask you to approve access in your banking app every 90 days or so; Tallied reminds you when that's due.
        </p>
      </Card>
      <ProductId />
      <Brokers />
      <OpenBanking />
      <AddBank open={adding} onClose={() => setAdding(false)} onCreated={(c) => (setAdding(false), setSyncing(c))} />
      <SyncDialog conn={syncing} onClose={() => (setSyncing(null), conns.refetch())} />
    </>
  );
}

type ProductStatus = { set: boolean; hint: string | null; length: number };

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
    <Card>
      <CardHeader
        title="FinTS product ID"
        subtitle={
          s?.set
            ? `Set: ${s.length} characters, ending ${s.hint}. Compare with your registration letter.`
            : "Not set. Banks only talk to registered software; the registration is free."
        }
        action={
          me?.is_admin && !editing ? (
            <Button size="sm" onClick={() => setEditing(true)}>{s?.set ? "Change" : "Enter ID"}</Button>
          ) : undefined
        }
      />
      {editing && (
        <form className="space-y-3 px-5 pb-5" onSubmit={(e) => (e.preventDefault(), save.mutate(value))}>
          <Field label="Registration ID" hint="Exactly as in the registration email or letter; spaces are ignored. It's stored encrypted and never shown again.">
            <Input required autoFocus autoComplete="off" spellCheck={false} value={value} onChange={(e) => setValue(e.target.value)} className="font-mono" />
          </Field>
          <ErrorNote error={save.error} />
          <div className="flex flex-wrap gap-2">
            <Button type="submit" variant="primary" loading={save.isPending}>Save</Button>
            <Button type="button" variant="ghost" onClick={() => (setEditing(false), save.reset())}>Cancel</Button>
            {s?.set && (
              <Button type="button" variant="ghost" className="ml-auto" onClick={() => save.mutate("")}>
                Remove
              </Button>
            )}
          </div>
        </form>
      )}
    </Card>
  );
}

function AddBank({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (c: Conn) => void }) {
  const [step, setStep] = useState<"login" | "mechanism">("login");
  const [f, setF] = useState({ name: "", blz: "", server_url: "", login: "", customer_id: "", pin: "" });
  const [conn, setConn] = useState<Conn | null>(null);
  const [mechs, setMechs] = useState<{ id: string; name: string; decoupled: boolean }[]>([]);
  const [mech, setMech] = useState("");
  const [media, setMedia] = useState<string[]>([]);
  const [medium, setMedium] = useState("");
  useEffect(() => {
    if (open) {
      setStep("login");
      setConn(null);
    }
  }, [open]);
  const create = useMutation({
    mutationFn: async () => {
      const c = await post<Conn>("/bank-connections", { ...f, customer_id: f.customer_id || null });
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
  return (
    <Dialog open={open} onClose={onClose} title="Connect a bank">
      {step === "login" ? (
        <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), create.mutate())}>
          <Field label="Name"><Input required value={f.name} onChange={set("name")} placeholder="My bank" /></Field>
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
          <Field label="Online-banking PIN"><Input required type="password" autoComplete="current-password" value={f.pin} onChange={set("pin")} /></Field>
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
      )}
    </Dialog>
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

// --- brokers without FinTS (Trade Republic) --------------------------------------------------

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

function Brokers() {
  const available = useQuery({ queryKey: ["broker-available"], queryFn: () => get<{ traderepublic: boolean }>("/broker-connections/available") });
  const brokers = useQuery({ queryKey: ["broker-connections"], queryFn: () => get<Broker[]>("/broker-connections") });
  const [adding, setAdding] = useState(false);
  const [syncing, setSyncing] = useState<Broker | null>(null);
  const toast = useToast();
  const remove = useMutation({
    mutationFn: (id: number) => del(`/broker-connections/${id}`),
    onSuccess: () => (brokers.refetch(), toast.ok("Connection removed")),
    onError: (e) => toast.error(e),
  });
  if (available.data && !available.data.traderepublic && !brokers.data?.length) {
    return (
      <Card className="p-5 text-sm text-muted">
        Trade Republic sync isn't installed on this server. It's optional: see the Trade Republic guide in the docs.
      </Card>
    );
  }
  return (
    <>
      <Card>
        <CardHeader
          title="Trade Republic"
          subtitle="Through pytr, an unofficial client. Read-only: orders, savings plans and payouts are blocked in code."
          action={<Button size="sm" variant="primary" icon={Plus} onClick={() => setAdding(true)}>Connect</Button>}
        />
        {brokers.data?.length === 0 && <p className="px-5 pb-5 text-sm text-muted">Not connected.</p>}
        <ul className="divide-y divide-line/60 pb-2">
          {brokers.data?.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-3 px-5 py-4">
              <span className="inline-flex size-10 items-center justify-center rounded-xl bg-surface-2"><Smartphone className="size-5 text-muted" /></span>
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-2 font-medium">
                  {c.name}
                  {c.status === "ok" && <Badge tone="pos">connected</Badge>}
                  {c.status === "login_required" && <Badge tone="warn">login needed</Badge>}
                  {c.status === "error" && <Badge tone="neg">error</Badge>}
                  {c.status === "new" && <Badge>not synced yet</Badge>}
                </span>
                <span className="block text-xs text-muted">
                  {c.phone_hint} · {c.last_success_at ? <>Last sync {timeAgo(c.last_success_at)}</> : "Never synced"}
                </span>
                {c.status_message && <span className="mt-1 block text-xs text-neg">{c.status_message}</span>}
              </span>
              <Button size="sm" icon={RefreshCw} onClick={() => setSyncing(c)}>Sync now</Button>
              <Button
                size="sm"
                variant="ghost"
                icon={Trash2}
                aria-label={`Remove ${c.name}`}
                title="Remove connection"
                loading={remove.isPending && remove.variables === c.id}
                onClick={() => confirm(`Remove the connection to ${c.name}? Its accounts and transactions stay.`) && remove.mutate(c.id)}
              />
            </li>
          ))}
        </ul>
        <p className="px-5 pb-5 text-xs text-muted">
          Buys, sells and savings plans are booked as transfers to a depot account, so investing never counts as income or spending. Logging in keeps your phone
          logged in; Trade Republic asks you to confirm in its app.
        </p>
      </Card>
      <AddBroker open={adding} onClose={() => setAdding(false)} onCreated={(c) => (setAdding(false), brokers.refetch(), setSyncing(c))} />
      <BrokerSyncDialog conn={syncing} onClose={() => (setSyncing(null), brokers.refetch())} />
    </>
  );
}

function AddBroker({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: (c: Broker) => void }) {
  const [f, setF] = useState({ name: "Trade Republic", phone: "", pin: "" });
  const create = useMutation({
    mutationFn: () => post<Broker>("/broker-connections", { ...f, phone: f.phone.replace(/[\s/-]/g, "").replace(/^00/, "+").replace(/^0/, "+49") }),
    onSuccess: (c) => (setF((x) => ({ ...x, pin: "" })), onCreated(c)),
  });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  return (
    <Dialog open={open} onClose={onClose} title="Connect Trade Republic">
      <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), create.mutate())}>
        <p className="text-sm text-muted">
          Tallied logs in like Trade Republic's web app, through the open-source client pytr. Trade Republic doesn't offer this officially, so it can stop
          working when they change something.
        </p>
        <Field label="Name"><Input required value={f.name} onChange={set("name")} /></Field>
        <Field label="Phone number" hint="The one you log in with, e.g. +49 151 23456789.">
          <Input required type="tel" autoComplete="tel" value={f.phone} onChange={set("phone")} placeholder="+49…" />
        </Field>
        <Field label="PIN" hint="Your 4-digit Trade Republic PIN. Stored encrypted.">
          <Input required type="password" inputMode="numeric" pattern="\d{4}" maxLength={4} autoComplete="current-password" value={f.pin} onChange={set("pin")} />
        </Field>
        <ErrorNote error={create.error} />
        <Button variant="primary" className="w-full" type="submit" loading={create.isPending}>Continue to login</Button>
      </form>
    </Dialog>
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

/** Banks without FinTS (e.g. Revolut) through Enable Banking, a licensed PSD2 service. */
function OpenBanking() {
  const { data: me } = useMe();
  const app = useQuery({ queryKey: ["open-banking-app"], queryFn: () => get<ObApp>("/open-banking/app"), staleTime: 60_000 });
  const conns = useQuery({ queryKey: ["open-banking-connections"], queryFn: () => get<ObConn[]>("/open-banking/connections") });
  const [setup, setSetup] = useState(false);
  const [adding, setAdding] = useState(false);
  const [syncing, setSyncing] = useState<ObConn | null>(null);
  const [autoStart, setAutoStart] = useState(false);
  const [params, setParams] = useSearchParams();
  const toast = useToast();

  // Back from the bank's approval page.
  useEffect(() => {
    const id = Number(params.get("open_banking"));
    const error = params.get("open_banking_error");
    const connected = params.get("open_banking_connected");
    if (!error && !connected) return;
    if (error) toast.error(error);
    if (connected && conns.data) {
      const c = conns.data.find((x) => x.id === id);
      if (c) (setAutoStart(true), setSyncing(c));
    }
    if (error || conns.data) setParams({}, { replace: true });
  }, [params, conns.data, setParams, toast]);

  const renew = useMutation({
    mutationFn: (id: number) => post<{ url: string }>(`/open-banking/connections/${id}/authorize`, { language: lang() }),
    onSuccess: (r) => toBank(r.url),
    onError: (e) => toast.error(e),
  });
  const remove = useMutation({
    mutationFn: (id: number) => del(`/open-banking/connections/${id}`),
    onSuccess: () => (conns.refetch(), toast.ok("Connection removed")),
    onError: (e) => toast.error(e),
  });
  const a = app.data;
  const ready = !!a?.set && a.libraries;

  return (
    <>
      <Card>
        <CardHeader
          title="Other banks"
          subtitle="Banks without FinTS, such as Revolut, through Enable Banking (a licensed open-banking service). Read-only."
          action={
            ready ? (
              <Button size="sm" variant="primary" icon={Plus} onClick={() => setAdding(true)}>Connect</Button>
            ) : me?.is_admin ? (
              <Button size="sm" onClick={() => setSetup(true)}>Set up</Button>
            ) : undefined
          }
        />
        {a && !a.set && (
          <p className="px-5 pb-4 text-sm text-muted">
            Needs your own free Enable Banking application (see the open banking guide in the docs){me?.is_admin ? "; then enter it here." : "; an admin enters it here."}
          </p>
        )}
        {a?.set && (
          <div className="space-y-1 px-5 pb-4 text-xs text-muted">
            <p>
              Application {a.name ? <>“{a.name}”</> : a.app_id}
              {a.environment && <> · {a.environment.toLowerCase()}</>}
              {me?.is_admin && (
                <button className="ml-2 text-accent hover:underline" onClick={() => setSetup(true)}>Change</button>
              )}
            </p>
            {a.error && <p className="text-neg">{a.error}</p>}
            {a.active === false && <p className="text-warn">The application isn't active yet: link your accounts in Enable Banking's control panel (restricted mode).</p>}
            {a.redirect_registered === false && (
              <p className="text-warn">
                Add this redirect URL to the application in Enable Banking's control panel: <code className="break-all">{a.redirect_url}</code>
              </p>
            )}
          </div>
        )}
        {!!conns.data?.length && (
          <ul className="divide-y divide-line/60 border-t border-line/60 pb-2">
            {conns.data.map((c) => {
              const days = c.valid_until ? Math.round((new Date(c.valid_until).getTime() - Date.now()) / 86400000) : null;
              const needsApproval = c.status === "auth_required" || !c.has_session || (days !== null && days <= 14);
              return (
                <li key={c.id} className="flex flex-wrap items-center gap-3 px-5 py-4">
                  <span className="inline-flex size-10 items-center justify-center rounded-xl bg-surface-2"><Landmark className="size-5 text-muted" /></span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-2 font-medium">
                      {c.name}
                      {c.status === "ok" && <Badge tone="pos">connected</Badge>}
                      {c.status === "auth_required" && <Badge tone="warn">approval needed</Badge>}
                      {c.status === "error" && <Badge tone="neg">error</Badge>}
                      {c.status === "new" && <Badge>not synced yet</Badge>}
                    </span>
                    <span className="block text-xs text-muted">
                      {c.accounts.filter((x) => !x.ignored).length} accounts · {c.last_success_at ? <>Last sync {timeAgo(c.last_success_at)}</> : "Never synced"}
                      {days !== null && c.has_session && <> · approval valid {days > 0 ? `for ${days} more days` : "— renew now"}</>}
                    </span>
                    {c.status_message && <span className="mt-1 block text-xs text-neg">{c.status_message}</span>}
                  </span>
                  {needsApproval && ready && (
                    <Button size="sm" variant="primary" icon={ExternalLink} loading={renew.isPending && renew.variables === c.id} onClick={() => renew.mutate(c.id)}>
                      {c.has_session ? "Renew" : "Approve"}
                    </Button>
                  )}
                  {c.has_session && c.status !== "auth_required" && (
                    <Button size="sm" icon={RefreshCw} disabled={!ready} onClick={() => (setAutoStart(false), setSyncing(c))}>Sync now</Button>
                  )}
                  <Button
                    size="sm"
                    variant="ghost"
                    icon={Trash2}
                    aria-label={`Remove ${c.name}`}
                    title="Remove connection"
                    loading={remove.isPending && remove.variables === c.id}
                    onClick={() => confirm(`Remove the connection to ${c.name}? Access at the bank ends; its accounts and transactions stay.`) && remove.mutate(c.id)}
                  />
                </li>
              );
            })}
          </ul>
        )}
        {ready && (
          <p className="px-5 pb-5 text-xs text-muted">
            You approve access on your bank's own page; it lasts up to 180 days, and Tallied reminds you before it ends. Your transactions pass through Enable Banking on
            their way here.
          </p>
        )}
      </Card>
      {me?.is_admin && <ObAppDialog open={setup} app={a} onClose={() => setSetup(false)} />}
      <AddOpenBank open={adding} onClose={() => setAdding(false)} />
      <ObSyncDialog conn={syncing} autoStart={autoStart} onClose={() => (setSyncing(null), setAutoStart(false), conns.refetch())} />
    </>
  );
}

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

function AddOpenBank({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [country, setCountry] = useState("DE");
  const [q, setQ] = useState("");
  const [bank, setBank] = useState<ObBank | null>(null);
  const [business, setBusiness] = useState(false);
  const banks = useQuery({
    queryKey: ["open-banking-banks", country],
    queryFn: () => get<ObBank[]>(`/open-banking/banks?country=${country}`),
    enabled: open,
    staleTime: 3600_000,
  });
  const connect = useMutation({
    mutationFn: () =>
      post<{ url: string }>("/open-banking/connections", {
        aspsp_name: bank!.name,
        aspsp_country: bank!.country,
        psu_type: business ? "business" : "personal",
        language: lang(),
      }),
    onSuccess: (r) => toBank(r.url),
  });
  const shown = (banks.data ?? []).filter((b) => b.name.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <Dialog open={open} onClose={onClose} title="Connect a bank">
      <div className="space-y-4">
        <div className="flex gap-2">
          <div className="w-24 shrink-0">
            <Select aria-label="Country" value={country} onChange={(e) => (setCountry(e.target.value), setBank(null))}>
              {OB_COUNTRIES.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </Select>
          </div>
          <Input aria-label="Search banks" placeholder="Search, e.g. Revolut" value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
        </div>
        <ul className="max-h-72 divide-y divide-line/60 overflow-y-auto rounded-2xl border border-line">
          {banks.isLoading && (
            <li className="flex justify-center py-6">
              <Spinner className="size-6" />
            </li>
          )}
          {banks.error && (
            <li className="p-4">
              <ErrorNote error={banks.error} />
            </li>
          )}
          {banks.data && !shown.length && <li className="p-4 text-sm text-muted">No bank by that name in {country}. Some banks (like Revolut) are listed under their home country.</li>}
          {shown.map((b) => (
            <li key={b.name}>
              <button
                type="button"
                className={cx("flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm hover:bg-surface-2", bank?.name === b.name && "bg-accent/10")}
                onClick={() => (setBank(b), setBusiness(false))}
              >
                {b.logo ? <img src={b.logo} alt="" className="size-6 rounded object-contain" /> : <Landmark className="size-5 text-muted" />}
                <span className="flex-1">{b.name}</span>
                {b.beta && <Badge>beta</Badge>}
              </button>
            </li>
          ))}
        </ul>
        {bank && bank.psu_types.includes("business") && (
          <Field label="Account type">
            <Select value={business ? "business" : "personal"} onChange={(e) => setBusiness(e.target.value === "business")}>
              {bank.psu_types.includes("personal") && <option value="personal">Personal</option>}
              <option value="business">Business</option>
            </Select>
          </Field>
        )}
        <p className="text-xs text-muted">You'll approve read-only access on {bank ? bank.name : "your bank"}'s own page and come back here.</p>
        <ErrorNote error={connect.error} />
        <Button variant="primary" className="w-full" icon={ExternalLink} disabled={!bank} loading={connect.isPending} onClick={() => connect.mutate()}>
          Continue to {bank ? bank.name : "the bank"}
        </Button>
      </div>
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
      <Card>
        <CardHeader
          title="API tokens"
          subtitle="For scripts and AI assistants (MCP). Each token only gets the permissions you tick."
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
        <div>
          <p>Connect an AI assistant with the built-in MCP server:</p>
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
