import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowLeft, CheckCircle2, Columns3, FileSpreadsheet, FileUp, History, Sparkles, Undo2, Upload } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, ErrorNote, Field, Input, Money, PageHeader, Select, Spinner } from "@/components/ui";
import { api, del, get } from "@/lib/api";
import { cx, date, isOwn, money, timeAgo } from "@/lib/format";
import { useAccounts, useLedgerRefresh } from "@/lib/queries";
import { canSettle, type PlanStep, planText, sortPlan, startsSkipped } from "@/lib/shared";
import { AccountDialog } from "./Accounts";

type Preview = { date: string; amount: string; currency: string | null; counterparty: string | null; description: string; pending: boolean };
type CsvConfig = { delimiter: string; encoding: string; skip_rows: number; decimal: string; date_format: string; columns: Record<string, number>; description_columns: number[]; invert_amount: boolean };
type FgAccount = { key: string; name: string; iban_last4: string | null; count: number; first_date: string; last_date: string; account_id: number | null; balance?: string | null; currency?: string; settled?: boolean };
type Detect = {
  format: "csv" | "camt" | "mt940" | "finanzguru" | "firefly" | "splitwise" | "finanzgurusplit" | "tricount";
  /** The app or bank it was recognised as; null means the user has to check the columns. */
  source: string | null;
  accounts?: FgAccount[];
  split_parts_skipped?: number;
  /** Shared expenses: who is in the group, and which of them the user is (null: ask). */
  people?: string[];
  me?: string | null;
  /** false: the file lacks what the others added. */
  complete?: boolean;
  /** Firefly III: own account ID → first day its bank sync covers. */
  synced_from?: Record<string, string>;
  split_bookings?: number;
  filename: string;
  count: number;
  errors: string[];
  preview: Preview[];
  account_id: number | null;
  iban_last4: string | null;
  first_date: string | null;
  last_date: string | null;
  config?: CsvConfig;
  header?: string[];
  rows?: string[][];
  header_key?: string;
  profile_id?: number;
};
type BalanceCheck = { account_id: number; account: string; date?: string; finanzguru?: string; tallied?: string; matches?: boolean; opening_set?: { from: string; to: string } };
type SharedResult = {
  /** Shared expenses: payments the bank bookings don't show, so they were left out. */
  not_found?: { date: string; description: string; amount: string; currency: string }[];
  linked?: number;
  removed?: number;
  group_balances?: { account_id: number; account: string; currency: string; app: string; tallied: string }[];
};
type Result = SharedResult & { batch_id: number; total: number; created: number; duplicates: number; transfers_matched: number; pending_replaced: number; annotated?: number; split?: number; errors: string[]; balances?: BalanceCheck[]; transfers_unpaired?: number; already_synced?: number };
type Batch = { id: number; importer: string; filename: string | null; started_at: string; status: string; stats: Partial<Result> };

const MAPPABLE: [string, string][] = [
  ["date", "Date"],
  ["value_date", "Value date"],
  ["amount", "Amount"],
  ["debit", "Debit (out)"],
  ["credit", "Credit (in)"],
  ["counterparty", "Payee / payer"],
  ["payee", "Payee (money out)"],
  ["payer", "Payer (money in)"],
  ["iban", "Counterparty IBAN"],
  ["description", "Description"],
  ["booking_text", "Booking text"],
  ["currency", "Currency"],
  ["category", "Category"],
  ["direction", "Debit/credit marker"],
  ["own_iban", "Your account's IBAN"],
];
const PREVIEW_ROWS = 15;
const FORMAT_LABEL = { csv: "CSV", camt: "camt (ISO 20022)", mt940: "MT940", finanzguru: "Finanzguru export", firefly: "Firefly III export", splitwise: "Splitwise export", finanzgurusplit: "Finanzguru Split download", tricount: "Tricount group" };

export default function Import() {
  const [file, setFile] = useState<File | null>(null);
  // A Tricount sharing link instead of a file.
  const [link, setLink] = useState("");
  // Shared expenses paid in cash (or from an account without a sync): book them there.
  const [paidFrom, setPaidFrom] = useState("");
  // Bank payments the user said don't belong to an entry: [entry, transaction].
  const [rejected, setRejected] = useState<[string, number][]>([]);
  // Groups of an incomplete file where nobody owes anything any more.
  const [settled, setSettled] = useState<string[]>([]);
  const [detect, setDetect] = useState<Detect | null>(null);
  const [config, setConfig] = useState<CsvConfig | null>(null);
  const [preview, setPreview] = useState<{ count: number; errors: string[]; preview: Preview[] } | null>(null);
  const [accountId, setAccountId] = useState<string>("");
  // The user chose to map the columns although the file was recognised.
  const [manual, setManual] = useState(false);
  // Finanzguru and Firefly III: their account key → Tallied account ID, "new" or "skip".
  const [fgMap, setFgMap] = useState<Record<string, string>>({});
  const [profile, setProfile] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [newAccount, setNewAccount] = useState(false);
  const [drag, setDrag] = useState(false);
  const { data: accounts } = useAccounts();
  const own = (accounts ?? []).filter((a) => isOwn(a.type));
  const shared = detect?.format === "splitwise" || detect?.format === "finanzgurusplit" || detect?.format === "tricount";
  const multi = shared || detect?.format === "finanzguru" || detect?.format === "firefly";
  const refresh = useLedgerRefresh();
  const toast = useToast();

  const detectM = useMutation({
    mutationFn: ({ file, byHand, me }: { file: File | null; byHand?: boolean; me?: string }) => {
      const form = new FormData();
      if (file) form.append("file", file);
      else form.append("link", link.trim());
      if (me) form.append("me", me);
      if (byHand) form.append("format", "csv");
      return api<Detect>("POST", "/imports/detect", { form });
    },
    onSuccess: (d, { byHand }) => {
      setDetect(d);
      setManual(!!byHand);
      setConfig(d.config ?? null);
      setPreview(null);
      if (d.account_id) setAccountId(String(d.account_id));
      setFgMap(Object.fromEntries((d.accounts ?? []).map((a) => [a.key, a.account_id ? String(a.account_id) : startsSkipped(d, a) ? "skip" : "new"])));
      setSettled((d.accounts ?? []).filter((a) => a.settled && canSettle(d, a)).map((a) => a.key));
    },
  });

  const pick = useCallback(
    (f: File | undefined) => {
      if (!f) return;
      setFile(f);
      setResult(null);
      detectM.mutate({ file: f });
    },
    [detectM],
  );

  // Re-preview when the CSV mapping changes.
  useEffect(() => {
    if (!file || !config || detect?.format !== "csv") return;
    const t = setTimeout(() => {
      const form = new FormData();
      form.append("file", file);
      form.append("format", "csv");
      form.append("config", JSON.stringify(config));
      api<{ count: number; errors: string[]; preview: Preview[] }>("POST", "/imports/preview", { form })
        .then(setPreview)
        .catch((e) => setPreview({ count: 0, errors: [e.message], preview: [] }));
    }, 300);
    return () => clearTimeout(t);
  }, [config, file, detect?.format]);

  const importForm = () => {
      const form = new FormData();
      if (file) form.append("file", file);
      else form.append("link", link.trim());
      form.append("format", detect!.format);
      if (shared) {
        form.append("me", detect!.me ?? "");
        if (paidFrom) form.append("paid_from", paidFrom);
        form.append("rejected", JSON.stringify(rejected));
        form.append("settled", JSON.stringify(settled));
      }
      if (multi) {
        form.append("accounts", JSON.stringify(fgMap));
        return form;
      }
      form.append("account_id", accountId || String(own[0]?.id ?? ""));
      if (config) form.append("config", JSON.stringify({ ...config, header_key: detect?.header_key }));
      if (profile) form.append("save_profile", profile);
      return form;
  };
  // Shared expenses: the server runs the import without keeping it, and says what it did.
  const plan = useQuery({
    queryKey: ["import-plan", detect, fgMap, paidFrom, rejected, settled],
    queryFn: () => {
      const form = importForm();
      form.append("dry_run", "true");
      return api<{ plan: PlanStep[] }>("POST", "/imports", { form });
    },
    enabled: shared && !!detect?.me && Object.values(fgMap).some((v) => v !== "skip") && !result,
    placeholderData: (old) => old,
    retry: false,
    gcTime: 0,
  });

  const settle = (key: string, on: boolean) => {
    setSettled(on ? [...settled, key] : settled.filter((k) => k !== key));
    if (on && fgMap[key] === "skip") setFgMap({ ...fgMap, [key]: "new" });
  };

  const run = useMutation({
    mutationFn: () => api<Result>("POST", "/imports", { form: importForm() }),
    onSuccess: (r) => {
      setResult(r);
      refresh();
    },
  });

  const reset = () => {
    setFile(null);
    setLink("");
    setPaidFrom("");
    setRejected([]);
    setDetect(null);
    setConfig(null);
    setResult(null);
    setPreview(null);
    setManual(false);
  };

  // A CSV already has its guessed mapping; a multi-account export is read again as plain CSV.
  const mapByHand = () => (detect?.format === "csv" ? setManual(true) : file && detectM.mutate({ file, byHand: true }));

  const shown = preview ?? detect;
  const fgCount = (detect?.accounts ?? []).filter((a) => fgMap[a.key] !== "skip").reduce((n, a) => n + a.count, 0);

  return (
    <div className="space-y-6">
      <PageHeader title="Import" subtitle="Bring in statements from any bank or app: CSV, Excel, Finanzguru and Firefly III exports, camt.052/053 or MT940, and shared expenses from Splitwise, Finanzguru Split or Tricount. Category columns carry over, and re-importing overlapping files is safe." />

      {result ? (
        <Card className="animate-in p-8 text-center">
          <CheckCircle2 className="mx-auto size-12 text-accent" />
          <h2 className="font-display mt-4 text-4xl">{result.created} new transaction{result.created === 1 ? "" : "s"}</h2>
          <p className="mt-2 text-sm text-muted">
            {result.duplicates > 0 && <>{result.duplicates} already known · </>}
            {(result.annotated ?? 0) > 0 && <>{result.annotated} known ones got tags or a note · </>}
            {(result.split ?? 0) > 0 && <>{result.split} split into parts · </>}
            {(result.linked ?? 0) > 0 && <>{result.linked} of your payments reduced to your share · </>}
            {(result.removed ?? 0) > 0 && <>{result.removed} changed or deleted in the app since last time · </>}
            {result.transfers_matched > 0 && <>{result.transfers_matched} matched as transfers · </>}
            {result.pending_replaced > 0 && <>{result.pending_replaced} pending bookings settled · </>}
            categorised automatically where possible.
          </p>
          {result.transfers_unpaired ? (
            <p className="mx-auto mt-2 max-w-md text-xs text-muted">
              {result.transfers_unpaired} transfer{result.transfers_unpaired === 1 ? "" : "s"} from {detect?.source} could not be linked to the other account{detect?.format === "firefly" ? " (not imported, already synced or in another currency)" : " (you didn't import it or didn't link it in Finanzguru)"}, so they count as income or spending.
            </p>
          ) : null}
          {result.not_found?.length ? (
            <div className="mx-auto mt-5 max-w-md text-left text-sm">
              <p className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warn" />
                <span>
                  {result.not_found.length} payment{result.not_found.length === 1 ? " wasn't" : "s weren't"} found among your bank bookings and {result.not_found.length === 1 ? "was" : "were"} left out. Import the group again once your bank has {result.not_found.length === 1 ? "it" : "them"}, or choose the account you paid from.
                </span>
              </p>
              <ul className="mt-2 space-y-1 pl-6 text-xs text-muted">
                {result.not_found.slice(0, 8).map((m, i) => (
                  <li key={i} className="flex gap-2">
                    <span className="whitespace-nowrap">{date(m.date)}</span>
                    <span className="min-w-0 flex-1 truncate">{m.description}</span>
                    <Money value={m.amount} currency={m.currency} signed />
                  </li>
                ))}
                {result.not_found.length > 8 && <li>and {result.not_found.length - 8} more</li>}
              </ul>
            </div>
          ) : null}
          {result.group_balances?.map((b) => (
            <p key={b.account_id} className="mx-auto mt-3 max-w-md text-sm">
              <span className="font-medium">{b.account}</span>:{" "}
              {Number(b.app) === Number(b.tallied) ? (
                <>balance <Money value={b.tallied} currency={b.currency} signed /> matches {detect?.source}.</>
              ) : (
                <>Tallied has <Money value={b.tallied} currency={b.currency} signed />, {detect?.source} <Money value={b.app} currency={b.currency} signed />.</>
              )}
            </p>
          ))}
          {result.already_synced ? (
            <p className="mx-auto mt-2 max-w-md text-xs text-muted">{result.already_synced} left out: your bank sync already covers those days.</p>
          ) : null}
          {result.errors.length > 0 && <ErrorNote error={`${result.errors.length} rows skipped: ${result.errors.slice(0, 3).join("; ")}`} />}
          {result.balances?.some((b) => b.finanzguru) && (
            <ul className="mx-auto mt-5 max-w-md space-y-1.5 text-left text-sm">
              {result.balances.filter((b) => b.finanzguru).map((b) => (
                <li key={b.account_id} className="flex items-start gap-2">
                  {b.matches ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-accent" /> : <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warn" />}
                  <span>
                    <span className="font-medium">{b.account}</span>:{" "}
                    {b.matches ? (
                      <>balance <Money value={b.tallied!} /> matches Finanzguru on {date(b.date!)}.</>
                    ) : (
                      <>
                        Tallied has <Money value={b.tallied!} />, Finanzguru <Money value={b.finanzguru!} /> on {date(b.date!)}. Older transactions in this account from
                        another import, or a missing one, can cause this.
                      </>
                    )}
                    {b.opening_set && (
                      <span className="block text-xs text-muted">
                        Opening balance set to <Money value={b.opening_set.to} /> (the balance before the first booking in the file).
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <div className="mt-6 flex justify-center gap-2">
            <Button onClick={reset} icon={FileUp}>Import another</Button>
            <Link to="/transactions?q=is:uncategorized"><Button variant="primary">Review transactions</Button></Link>
          </div>
        </Card>
      ) : !detect ? (
        <div className="space-y-4">
        <label
          onDragOver={(e) => (e.preventDefault(), setDrag(true))}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            pick(e.dataTransfer.files[0]);
          }}
          className={cx(
            "flex cursor-pointer flex-col items-center justify-center rounded-3xl border-2 border-dashed px-6 py-20 text-center transition",
            drag ? "border-accent bg-accent-soft" : "border-line bg-surface hover:border-accent/60",
          )}
        >
          <input type="file" className="sr-only" accept=".json,.csv,.txt,.xlsx,.xml,.zip,.sta,.mt940,.940" onChange={(e) => pick(e.target.files?.[0])} />
          {detectM.isPending ? <Spinner className="size-8" /> : <Upload className="size-10 text-accent" />}
          <span className="font-display mt-4 text-3xl">Drop a statement here</span>
          <span className="mt-2 text-sm text-muted">or click to choose a file · up to 25 MB</span>
          {file && <ErrorNote error={detectM.error} />}
        </label>
        <Card className="p-5">
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              setFile(null);
              setResult(null);
              detectM.mutate({ file: null });
            }}
          >
            <div className="min-w-60 flex-1">
              <Field label="Or a Tricount sharing link" hint="In Tricount, open the group and share it. Tallied only reads the group and doesn't keep the link. Tricount offers no official way to do this, so it may stop working.">
                <Input value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://tricount.com/…" />
              </Field>
            </div>
            <Button type="submit" disabled={!link.trim()} loading={detectM.isPending && !file}>Read group</Button>
          </form>
          {!file && <ErrorNote error={detectM.error} />}
        </Card>
        </div>
      ) : (
        <div className="animate-in grid gap-6 lg:grid-cols-[1fr_340px]">
          <div className="min-w-0 space-y-6">
            <Card className="flex flex-wrap items-center gap-3 p-4">
              <FileSpreadsheet className="size-8 text-accent" />
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium">{detect.filename}</div>
                <div className="text-xs text-muted">
                  {FORMAT_LABEL[detect.format]} · {shown?.count ?? 0} transactions
                  {detect.first_date && <> · {date(detect.first_date, "long")} – {date(detect.last_date, "long")}</>}
                </div>
              </div>
              {detect.profile_id && <Badge tone="accent">saved mapping applied</Badge>}
              <Button size="sm" variant="ghost" icon={ArrowLeft} onClick={reset}>Other file</Button>
            </Card>

            <Card className="flex flex-wrap items-center gap-3 p-4">
              {detect.source && !manual ? (
                <>
                  <Sparkles className="size-5 shrink-0 text-accent" />
                  <p className="min-w-0 flex-1 text-sm">
                    Automatically recognised as <span className="font-medium">{detect.source}</span>.
                  </p>
                  {(detect.format === "csv" || (multi && file)) && (
                    <Button size="sm" variant="ghost" icon={Columns3} loading={detectM.isPending} onClick={mapByHand}>Not right? Map columns yourself</Button>
                  )}
                </>
              ) : (
                <>
                  <Columns3 className="size-5 shrink-0 text-muted" />
                  <p className="min-w-0 flex-1 text-sm">
                    {manual ? "Map the columns below." : "Not recognised. Check the columns below, then import."}
                  </p>
                  {manual && <Button size="sm" variant="ghost" loading={detectM.isPending} onClick={() => file && detectM.mutate({ file })}>Recognise automatically</Button>}
                </>
              )}
            </Card>
            <ErrorNote error={detectM.error} />

            {detect.format === "csv" && (manual || !detect.source) && config && detect.header && (
              <Card>
                <CardHeader title="Columns" subtitle="We guessed these. Fix anything that looks off; the preview updates live." />
                <div className="grid gap-3 px-5 pb-5 sm:grid-cols-2">
                  {MAPPABLE.map(([key, label]) => (
                    <Field key={key} label={label}>
                      <Select
                        value={config.columns[key] ?? ""}
                        onChange={(e) => {
                          const cols = { ...config.columns };
                          if (e.target.value === "") delete cols[key];
                          else cols[key] = Number(e.target.value);
                          setConfig({ ...config, columns: cols });
                        }}
                      >
                        <option value="">—</option>
                        {detect.header!.map((h, i) => <option key={i} value={i}>{h || `Column ${i + 1}`}</option>)}
                      </Select>
                    </Field>
                  ))}
                  <Field label="Decimal separator">
                    <Select value={config.decimal} onChange={(e) => setConfig({ ...config, decimal: e.target.value })}>
                      <option value=",">1.234,56</option>
                      <option value=".">1,234.56</option>
                    </Select>
                  </Field>
                  <Field label="Date format">
                    <Select value={config.date_format} onChange={(e) => setConfig({ ...config, date_format: e.target.value })}>
                      {["%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S"].map((f) => <option key={f} value={f}>{f.replaceAll("%", "")}</option>)}
                    </Select>
                  </Field>
                  <label className="flex items-center gap-2 text-sm sm:col-span-2">
                    <input type="checkbox" className="accent-[var(--accent)]" checked={config.invert_amount} onChange={(e) => setConfig({ ...config, invert_amount: e.target.checked })} />
                    Amounts have the wrong sign (spending shows as positive)
                  </label>
                </div>
              </Card>
            )}

            {shared ? (
              <PlanCard
                plan={fgCount && detect.me ? plan.data?.plan : undefined}
                loading={plan.isFetching}
                error={plan.error}
                hint={!detect.me ? "Choose who you are first." : !fgCount ? "Choose at least one group to import." : null}
                groups={detect.accounts!.length > 1}
                paidFrom={own.find((o) => String(o.id) === paidFrom)?.name}
                onReject={(s) => setRejected([...rejected, [s.id, s.bank!.id]])}
              />
            ) : (
            <Card>
              <CardHeader title="Preview" subtitle={shown?.errors?.length ? `${shown.errors.length} rows can't be read` : "First rows as Tallied will see them"} />
              <div className="overflow-x-auto pb-2">
                <table className="w-full table-fixed text-sm">
                  <colgroup>
                    <col className="w-20" />
                    <col className="w-[38%]" />
                    <col />
                    <col className="w-32" />
                  </colgroup>
                  <tbody className="divide-y divide-line/60">
                    {shown?.preview.slice(0, PREVIEW_ROWS).map((p, i) => (
                      <tr key={i}>
                        <td className="py-2 pr-3 pl-5 whitespace-nowrap text-muted">{date(p.date)}</td>
                        <td className="truncate py-2 pr-3 font-medium">{p.counterparty ?? "–"}</td>
                        <td className="truncate py-2 pr-3 text-muted">{p.description}</td>
                        <td className="py-2 pr-5 text-right whitespace-nowrap">
                          <Money value={p.amount} currency={p.currency ?? undefined} signed className={cx(Number(p.amount) > 0 ? "text-pos" : Number(p.amount) < 0 && "text-neg")} />
                          {p.pending && <span className="ml-1 text-xs text-warn">pending</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {(shown?.count ?? 0) > PREVIEW_ROWS && (
                  <p className="px-5 pt-2 text-xs text-faint">The first {PREVIEW_ROWS} of {shown!.count} rows.</p>
                )}
                {shown?.errors?.length ? <p className="px-5 pt-2 text-xs text-neg">{shown.errors.slice(0, 3).join(" · ")}</p> : null}
              </div>
            </Card>
            )}
          </div>

          <div className="space-y-4 lg:sticky lg:top-20 lg:self-start">
            <Card className="space-y-4 p-5">
              {multi ? (
                <div className="space-y-3">
                  {shared && (
                    <>
                      {detect.people!.length > 1 && <Field label="You are" hint="Only your share counts as spending.">
                        <Select value={detect.me ?? ""} disabled={detectM.isPending} onChange={(e) => e.target.value && detectM.mutate({ file, me: e.target.value })}>
                          <option value="">Choose…</option>
                          {detect.people!.map((p) => <option key={p} value={p}>{p}</option>)}
                        </Select>
                      </Field>}
                      <Field label="Payments your bank doesn't show" hint="Payments you made for the group are matched with your bank bookings, so nothing counts twice.">
                        <Select value={paidFrom} onChange={(e) => setPaidFrom(e.target.value)}>
                          <option value="">Leave out and list them</option>
                          {own.map((o) => <option key={o.id} value={o.id}>Book in {o.name}</option>)}
                        </Select>
                      </Field>
                    </>
                  )}
                  <p className="text-sm text-muted">
                    {shared ? <>Each group gets an account of its own. Its balance is what the others owe you, or what you owe them.</> : <>This file has {detect.accounts!.length} account{detect.accounts!.length === 1 ? "" : "s"}. Choose where each one goes; categories, tags and notes from {detect.source} come along.</>}
                  </p>
                  {shared && detect.complete === false && <p className="text-sm text-warn">This file only has what you added yourself. Groups that don't end at 0 probably lack what the others paid, so they start on "Don't import". If a group is settled, say so, and the missing part is added.</p>}
                  {detect.accounts!.map((a) => (
                    <div key={a.key} className="space-y-2">
                    <Field
                      label={a.name}
                      hint={`${a.count} transactions · ${date(a.first_date)} – ${date(a.last_date)}${a.iban_last4 ? ` · IBAN ending ${a.iban_last4}` : ""}${detect.synced_from?.[fgMap[a.key]] ? ` · Your bank sync covers this account from ${date(detect.synced_from[fgMap[a.key]])}; only older transactions are imported.` : ""}${a.balance ? ` · Balance in ${detect.source}: ${money(a.balance, a.currency)}` : ""}`}
                    >
                      <Select value={fgMap[a.key] ?? "new"} onChange={(e) => setFgMap({ ...fgMap, [a.key]: e.target.value })}>
                        <option value="new">+ New account “{a.name}”</option>
                        {own.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                        <option value="skip">Don't import</option>
                      </Select>
                    </Field>
                    {canSettle(detect, a) && (
                      <label className="flex items-start gap-2 text-sm">
                        <input type="checkbox" className="mt-1 accent-[var(--accent)]" checked={settled.includes(a.key)} onChange={(e) => settle(a.key, e.target.checked)} />
                        <span>This group is settled. Count the missing {money(a.balance!, a.currency)} as my spending.</span>
                      </label>
                    )}
                    </div>
                  ))}
                  {detect.split_bookings ? (
                    <p className="text-xs text-faint">{detect.split_bookings} split in {detect.source}: imported as one transaction with the same parts.</p>
                  ) : null}
                  {detect.split_parts_skipped ? (
                    <p className="text-xs text-faint">{detect.split_parts_skipped} split parts don't add up to their booking and are left out; the booking itself is imported.</p>
                  ) : null}
                </div>
              ) : (
                <Field label="Into account" hint={detect.iban_last4 ? `Statement is for an account ending ${detect.iban_last4}.` : undefined}>
                  <Select value={accountId} onChange={(e) => (e.target.value === "new" ? setNewAccount(true) : setAccountId(e.target.value))}>
                    <option value="">Choose…</option>
                    {own.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                    <option value="new">+ New account…</option>
                  </Select>
                </Field>
              )}
              {detect.format === "csv" && (manual || !detect.source) && (
                <Field label="Remember this mapping as" hint="Next time a file with these columns is detected automatically.">
                  <Input value={profile} onChange={(e) => setProfile(e.target.value)} placeholder="e.g. My bank CSV" />
                </Field>
              )}
              <ErrorNote error={run.error} />
              <Button
                variant="primary"
                className="w-full"
                disabled={multi ? !fgCount || (shared && (!detect.me || plan.isFetching || !!plan.error)) : !accountId || !shown?.count}
                loading={run.isPending}
                onClick={() => run.mutate()}
              >
                Import {multi ? fgCount : (shown?.count ?? 0)} transactions
              </Button>
              <p className="text-xs text-faint">{shared ? "Import the group again at any time: what changed in the app is updated here." : "Duplicates are skipped, transfers between your accounts are matched, and your rules run on everything new."}</p>
            </Card>
          </div>
        </div>
      )}

      <ImportHistory onUndo={() => toast.ok("Import undone")} />
      <AccountDialog open={newAccount} onClose={() => setNewAccount(false)} />
    </div>
  );
}

const PLAN_ROWS = 20;

/** What importing shared expenses will do, entry by entry. */
function PlanCard({ plan, loading, error, hint, groups, paidFrom, onReject }: { plan?: PlanStep[]; loading: boolean; error: unknown; hint: string | null; groups: boolean; paidFrom?: string; onReject: (s: PlanStep) => void }) {
  const [all, setAll] = useState(false);
  const steps = sortPlan(plan ?? []);
  const missing = steps.filter((s) => s.action === "missing").length;
  return (
    <Card>
      <CardHeader
        title={<span className="flex items-center gap-2">What will happen {loading && <Spinner className="size-4" />}</span>}
        subtitle={hint ?? (plan ? (steps.length ? `Nothing is imported yet. ${missing ? `${missing} of ${steps.length} entries will be left out.` : "Every entry found its place."}` : "Nothing new: everything is imported already.") : "Comparing with your bank bookings…")}
      />
      <ErrorNote error={hint ? null : error} />
      <ul className={cx("divide-y divide-line/60 pb-2", loading && "opacity-60")}>
        {steps.slice(0, all ? undefined : PLAN_ROWS).map((s) => (
          <li key={`${s.group}${s.id}`} className="flex items-start gap-3 px-5 py-3 text-sm">
            <span className="w-14 shrink-0 text-muted">{date(s.date)}</span>
            <div className="min-w-0 flex-1">
              <div className="font-medium break-words">{s.title || "No description"}{groups && <span className="font-normal text-muted"> · {s.group}</span>}</div>
              <div className={cx("text-xs", s.action === "missing" ? "text-warn" : "text-muted")}>{planText(s, paidFrom)}</div>
              {s.bank && (
                <div className="mt-1 text-xs">
                  Bank: {s.bank.payee}, {date(s.bank.date)}, {s.bank.account}{" "}
                  <button type="button" className="ml-1 text-accent underline" disabled={loading} onClick={() => onReject(s)}>Not this one</button>
                </div>
              )}
            </div>
            <div className="shrink-0 text-right">
              <Money value={s.cost} currency={s.currency} />
              {(s.action === "linked" || s.action === "share" || s.action === "paid_from") && Number(s.mine) !== 0 && (
                <div className="text-xs text-muted">yours <Money value={s.mine!} currency={s.currency} /></div>
              )}
            </div>
          </li>
        ))}
      </ul>
      {steps.length > PLAN_ROWS && !all && <div className="px-5 pb-4"><Button size="sm" variant="ghost" onClick={() => setAll(true)}>Show all {steps.length}</Button></div>}
    </Card>
  );
}

type BatchGroup = { key: number; filename: string; importer: string; started_at: string; ids: number[]; active: number[]; created: number; duplicates: number };

// One file import can create several batches (Finanzguru, Firefly III: one per account), so batches of the
// same file started within two minutes of each other are shown and undone together.
function groupBatches(batches: Batch[]): BatchGroup[] {
  const groups: BatchGroup[] = [];
  for (const b of batches) {
    const name = b.filename ?? b.importer;
    const last = groups[groups.length - 1];
    const close = last && last.filename === name && last.importer === b.importer && Math.abs(new Date(last.started_at).getTime() - new Date(b.started_at).getTime()) < 120_000;
    const g = close ? last : { key: b.id, filename: name, importer: b.importer, started_at: b.started_at, ids: [], active: [], created: 0, duplicates: 0 };
    if (!close) groups.push(g);
    g.ids.push(b.id);
    if (b.status !== "undone") g.active.push(b.id);
    g.created += b.stats.created ?? 0;
    g.duplicates += b.stats.duplicates ?? 0;
  }
  return groups;
}

function ImportHistory({ onUndo }: { onUndo: () => void }) {
  const batches = useQuery({ queryKey: ["transactions", "imports"], queryFn: () => get<Batch[]>("/imports", { limit: 500 }) });
  const refresh = useLedgerRefresh();
  const [showUndone, setShowUndone] = useState(false);
  const undo = useMutation({
    mutationFn: async (ids: number[]) => {
      for (const id of ids) await del(`/imports/${id}`);
    },
    onSuccess: () => (refresh(), onUndo()),
    onError: () => refresh(),
  });
  const groups = groupBatches(batches.data ?? []);
  if (!groups.length) return null;
  const active = groups.filter((g) => g.active.length);
  const undone = groups.filter((g) => !g.active.length);
  const allActive = active.flatMap((g) => g.active);
  return (
    <Card>
      <CardHeader
        title={<span className="flex items-center gap-2"><History className="size-4 text-muted" /> Imports</span>}
        action={
          active.length > 1 ? (
            <Button size="sm" variant="ghost" icon={Undo2} loading={undo.isPending && undo.variables?.length === allActive.length} onClick={() => confirm(`Delete the transactions from all ${active.length} imports?`) && undo.mutate(allActive)}>
              Undo all
            </Button>
          ) : undefined
        }
      />
      {!active.length && <p className="px-5 pb-2 text-sm text-muted">No active imports.</p>}
      <ul className="divide-y divide-line/60">
        {(showUndone ? groups : active).map((g) => (
          <li key={g.key} className={cx("flex items-center gap-3 px-5 py-2.5 text-sm", !g.active.length && "opacity-50")}>
            <span className="min-w-0 flex-1">
              <span className="block truncate">{g.filename}</span>
              <span className="text-xs text-muted">
                {timeAgo(g.started_at)} · {g.importer}{g.ids.length > 1 && ` · ${g.ids.length} accounts`} · {g.created} new, {g.duplicates} known
              </span>
            </span>
            {g.active.length ? (
              <Button size="sm" variant="ghost" icon={Undo2} loading={undo.isPending && undo.variables?.[0] === g.active[0]} onClick={() => confirm("Delete the transactions from this import?") && undo.mutate(g.active)}>
                Undo
              </Button>
            ) : (
              <Badge>undone</Badge>
            )}
          </li>
        ))}
      </ul>
      {undone.length > 0 && (
        <button type="button" className="px-5 pb-3 pt-1 text-xs text-muted hover:text-ink" onClick={() => setShowUndone(!showUndone)}>
          {showUndone ? "Hide undone imports" : `Show ${undone.length} undone`}
        </button>
      )}
    </Card>
  );
}
