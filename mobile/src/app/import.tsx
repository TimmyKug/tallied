import { useMutation, useQuery } from "@tanstack/react-query";
import * as DocumentPicker from "expo-document-picker";
import { router, Stack } from "expo-router";
import { AlertTriangle, ArrowLeft, CheckCircle2, Columns3, FileSpreadsheet, FileUp, Sparkles, Undo2, Upload } from "lucide-react-native";
import { useEffect, useState } from "react";
import { ActivityIndicator, Platform, Pressable, View } from "react-native";
import { NewAccount } from "@/components/NewAccount";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, CardHeader, Divider, ErrorNote, Field, Input, Money, Screen, Select, T, ToggleRow } from "@/components/ui";
import { api, del, get } from "@/lib/api";
import { confirm } from "@/lib/confirm";
import { date, isOwn, money, timeAgo } from "@/lib/format";
import { type CsvConfig, DATE_FORMATS, type Detect, FORMAT_LABEL, groupBatches, type Batch, type ImportResult, MAPPABLE, type Preview } from "@/lib/imports";
import { useAccounts, useLedgerRefresh } from "@/lib/queries";
import { canSettle, type PlanStep, planText, sortPlan, startsSkipped } from "@/lib/shared";
import { alpha, useTheme } from "@/lib/theme";

const PREVIEW_ROWS = 15;
type Picked = DocumentPicker.DocumentPickerAsset;

function formFor(f: Picked | null, extra: Record<string, string> = {}) {
  const form = new FormData();
  if (!f) {
    // A Tricount link instead: it is in `extra`.
  } else if (Platform.OS === "web" && f.file) form.append("file", f.file);
  // React Native's FormData takes a file as {uri, name, type}.
  else form.append("file", { uri: f.uri, name: f.name, type: f.mimeType ?? "application/octet-stream" } as unknown as Blob);
  for (const [k, v] of Object.entries(extra)) form.append(k, v);
  return form;
}

export default function Import() {
  const { c } = useTheme();
  const [file, setFile] = useState<Picked | null>(null);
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
  const [accountId, setAccountId] = useState<string | null>(null);
  // The user chose to map the columns although the file was recognised.
  const [manual, setManual] = useState(false);
  const [fgMap, setFgMap] = useState<Record<string, string>>({});
  const [profile, setProfile] = useState("");
  const [result, setResult] = useState<ImportResult | null>(null);
  const [newAccount, setNewAccount] = useState(false);
  const { data: accounts } = useAccounts();
  const own = (accounts ?? []).filter((a) => isOwn(a.type) && a.active);
  const shared = detect?.format === "splitwise" || detect?.format === "finanzgurusplit" || detect?.format === "tricount";
  const multi = shared || detect?.format === "finanzguru" || detect?.format === "firefly";
  // Servers before Firefly III support don't send `source`.
  const source = detect ? (detect.source ?? (detect.format === "csv" ? null : FORMAT_LABEL[detect.format])) : null;
  const refresh = useLedgerRefresh();

  const detectM = useMutation({
    mutationFn: ({ file, byHand, me }: { file: Picked | null; byHand?: boolean; me?: string }) =>
      api<Detect>("POST", "/imports/detect", { form: formFor(file, { ...(file ? {} : { link: link.trim() }), ...(byHand ? { format: "csv" } : {}), ...(me ? { me } : {}) }) }),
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

  const choose = async () => {
    const r = await DocumentPicker.getDocumentAsync({ copyToCacheDirectory: true, multiple: false });
    const f = r.assets?.[0];
    if (r.canceled || !f) return;
    setFile(f);
    setResult(null);
    detectM.mutate({ file: f });
  };

  // Re-preview when the CSV mapping changes.
  useEffect(() => {
    if (!file || !config || detect?.format !== "csv") return;
    const t = setTimeout(() => {
      api<{ count: number; errors: string[]; preview: Preview[] }>("POST", "/imports/preview", { form: formFor(file, { format: "csv", config: JSON.stringify(config) }) })
        .then(setPreview)
        .catch((e: Error) => setPreview({ count: 0, errors: [e.message], preview: [] }));
    }, 300);
    return () => clearTimeout(t);
  }, [config, file, detect?.format]);

  const sharedForm = (more: Record<string, string> = {}) =>
    formFor(file, {
      format: detect?.format ?? "",
      accounts: JSON.stringify(fgMap),
      me: detect?.me ?? "",
      rejected: JSON.stringify(rejected),
      settled: JSON.stringify(settled),
      ...(file ? {} : { link: link.trim() }),
      ...(paidFrom ? { paid_from: paidFrom } : {}),
      ...more,
    });
  // Shared expenses: the server runs the import without keeping it, and says what it did.
  const plan = useQuery({
    queryKey: ["import-plan", detect, fgMap, paidFrom, rejected, settled],
    queryFn: () => api<{ plan: PlanStep[] }>("POST", "/imports", { form: sharedForm({ dry_run: "true" }) }),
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
    mutationFn: () => {
      if (!detect || (!file && !link)) throw new Error("No file");
      if (shared) return api<ImportResult>("POST", "/imports", { form: sharedForm() });
      if (multi) return api<ImportResult>("POST", "/imports", { form: formFor(file, { format: detect.format, accounts: JSON.stringify(fgMap) }) });
      const extra: Record<string, string> = { format: detect.format, account_id: accountId ?? String(own[0]?.id ?? "") };
      if (config) extra.config = JSON.stringify({ ...config, header_key: detect.header_key });
      if (profile.trim()) extra.save_profile = profile.trim();
      return api<ImportResult>("POST", "/imports", { form: formFor(file, extra) });
    },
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
    setProfile("");
    setManual(false);
  };

  // A CSV already has its guessed mapping; a multi-account export is read again as plain CSV.
  const mapByHand = () => (detect?.format === "csv" ? setManual(true) : file && detectM.mutate({ file, byHand: true }));

  const shown = preview ?? detect;
  const fgCount = (detect?.accounts ?? []).filter((a) => fgMap[a.key] !== "skip").reduce((n, a) => n + a.count, 0);
  const accountOptions = [...own.map((a) => ({ value: String(a.id), label: a.name })), { value: "new", label: "+ New account…" }];

  return (
    <>
      <Stack.Screen options={{ title: "" }} />
      <Screen title="Import" subtitle="Statements from any bank or app: CSV, Excel, Finanzguru and Firefly III exports, camt.052/053 or MT940, and shared expenses from Splitwise, Finanzguru Split or Tricount. Re-importing overlapping files is safe.">
        {result ? (
          <Card style={{ padding: 24, alignItems: "center" }}>
            <CheckCircle2 size={44} color={c.accent} />
            <T v="heading" style={{ marginTop: 12, textAlign: "center" }}>
              {result.created} new transaction{result.created === 1 ? "" : "s"}
            </T>
            <T v="small" tone="muted" style={{ marginTop: 6, textAlign: "center" }}>
              {result.duplicates > 0 && `${result.duplicates} already known · `}
              {(result.split ?? 0) > 0 && `${result.split} split into parts · `}
              {(result.linked ?? 0) > 0 && `${result.linked} of your payments reduced to your share · `}
              {(result.removed ?? 0) > 0 && `${result.removed} changed or deleted in the app since last time · `}
              {result.transfers_matched > 0 && `${result.transfers_matched} matched as transfers · `}
              {result.pending_replaced > 0 && `${result.pending_replaced} pending bookings settled · `}
              categorised automatically where possible.
            </T>
            {result.transfers_unpaired ? (
              <T v="caption" tone="muted" style={{ marginTop: 6, textAlign: "center" }}>
                {result.transfers_unpaired} transfer{result.transfers_unpaired === 1 ? "" : "s"} from {source} could not be linked to the other account, so they count as income or spending.
              </T>
            ) : null}
            {result.not_found?.length ? (
              <View style={{ marginTop: 14, alignSelf: "stretch", gap: 4 }}>
                <View style={{ flexDirection: "row", gap: 8 }}>
                  <AlertTriangle size={16} color={c.warn} />
                  <T v="small" style={{ flex: 1 }}>
                    Left out, because your bank bookings don't show them: {result.not_found.length} payment{result.not_found.length === 1 ? "" : "s"}. Import the group again once your bank has {result.not_found.length === 1 ? "it" : "them"}, or choose the account you paid from.
                  </T>
                </View>
                {result.not_found.slice(0, 8).map((m, i) => (
                  <View key={i} style={{ flexDirection: "row", gap: 8, paddingLeft: 24 }}>
                    <T v="caption" tone="muted" numberOfLines={1} style={{ flex: 1 }}>
                      {date(m.date)} · {m.description}
                    </T>
                    <Money value={m.amount} currency={m.currency} signed />
                  </View>
                ))}
                {result.not_found.length > 8 ? (
                  <T v="caption" tone="muted" style={{ paddingLeft: 24 }}>
                    and {result.not_found.length - 8} more
                  </T>
                ) : null}
              </View>
            ) : null}
            {result.group_balances?.map((b) => (
              <T key={b.account_id} v="small" style={{ marginTop: 12, textAlign: "center" }}>
                {b.account}:{" "}
                {Number(b.app) === Number(b.tallied) ? (
                  <>
                    balance <Money value={b.tallied} currency={b.currency} signed /> matches {source}.
                  </>
                ) : (
                  <>
                    Tallied has <Money value={b.tallied} currency={b.currency} signed />, {source} <Money value={b.app} currency={b.currency} signed />.
                  </>
                )}
              </T>
            ))}
            {result.already_synced ? (
              <T v="caption" tone="muted" style={{ marginTop: 6, textAlign: "center" }}>
                {result.already_synced} left out: your bank sync already covers those days.
              </T>
            ) : null}
            {result.errors.length > 0 && <ErrorNote error={`${result.errors.length} rows skipped: ${result.errors.slice(0, 3).join("; ")}`} />}
            {result.balances
              ?.filter((b) => b.finanzguru)
              .map((b) => (
                <View key={b.account_id} style={{ flexDirection: "row", gap: 8, marginTop: 12, alignSelf: "stretch" }}>
                  {b.matches ? <CheckCircle2 size={16} color={c.accent} /> : <AlertTriangle size={16} color={c.warn} />}
                  <T v="small" style={{ flex: 1 }}>
                    <T v="small" weight="medium">
                      {b.account}
                    </T>
                    {b.matches ? (
                      <>
                        : balance <Money value={b.tallied ?? "0"} /> matches Finanzguru on {date(b.date ?? "")}.
                      </>
                    ) : (
                      <>
                        : Tallied has <Money value={b.tallied ?? "0"} />, Finanzguru <Money value={b.finanzguru ?? "0"} /> on {date(b.date ?? "")}.
                      </>
                    )}
                  </T>
                </View>
              ))}
            <View style={{ flexDirection: "row", gap: 10, marginTop: 20, alignSelf: "stretch" }}>
              <Button title="Another file" icon={FileUp} flex onPress={reset} />
              <Button title="Review" variant="primary" flex onPress={() => router.push({ pathname: "/transactions", params: { q: "is:uncategorized" } })} />
            </View>
          </Card>
        ) : !detect ? (
          <View style={{ gap: 16 }}>
          <Pressable
            onPress={choose}
            disabled={detectM.isPending}
            style={({ pressed }) => ({
              borderWidth: 2,
              borderStyle: "dashed",
              borderColor: pressed ? c.accent : c.border,
              backgroundColor: pressed ? c.accentSoft : c.card,
              borderRadius: 24,
              paddingVertical: 48,
              paddingHorizontal: 20,
              alignItems: "center",
            })}
          >
            {detectM.isPending ? <ActivityIndicator color={c.accent} size="large" /> : <Upload size={40} color={c.accent} />}
            <T v="heading" style={{ marginTop: 14 }}>
              {detectM.isPending ? "Reading…" : "Choose a statement"}
            </T>
            <T v="small" tone="muted" style={{ marginTop: 4 }}>
              CSV, XLSX, XML, ZIP, MT940 or JSON · up to 25 MB
            </T>
            {file ? <ErrorNote error={detectM.error} /> : null}
          </Pressable>
          <Card style={{ padding: 16 }}>
            <Field label="Or a Tricount sharing link" hint="In Tricount, open the group and share it. Tallied only reads the group and doesn't keep the link. Tricount offers no official way to do this, so it may stop working.">
              <Input value={link} onChangeText={setLink} placeholder="https://tricount.com/…" autoCapitalize="none" autoCorrect={false} keyboardType="url" />
            </Field>
            {file ? null : <ErrorNote error={detectM.error} />}
            <Button
              title="Read group"
              disabled={!link.trim()}
              loading={detectM.isPending && !file}
              onPress={() => {
                setFile(null);
                setResult(null);
                detectM.mutate({ file: null });
              }}
            />
          </Card>
          </View>
        ) : (
          <View style={{ gap: 16 }}>
            <Card style={{ padding: 14, flexDirection: "row", alignItems: "center", gap: 12 }}>
              <FileSpreadsheet size={28} color={c.accent} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <T weight="medium" numberOfLines={1}>
                  {detect.filename}
                </T>
                <T v="caption" tone="muted">
                  {FORMAT_LABEL[detect.format]} · {shown?.count ?? 0} transactions
                  {detect.first_date ? ` · ${date(detect.first_date)} – ${date(detect.last_date ?? "")}` : ""}
                </T>
                {detect.profile_id ? (
                  <View style={{ marginTop: 4, flexDirection: "row" }}>
                    <Badge tone="accent">saved mapping applied</Badge>
                  </View>
                ) : null}
              </View>
              <Button title="Other" size="sm" variant="ghost" icon={ArrowLeft} onPress={reset} />
            </Card>

            <Card style={{ padding: 14, gap: 10 }}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
                {source && !manual ? <Sparkles size={20} color={c.accent} /> : <Columns3 size={20} color={c.muted} />}
                <T v="small" style={{ flex: 1 }}>
                  {source && !manual ? `Automatically recognised as ${source}.` : manual ? "Map the columns below." : "Not recognised. Check the columns below, then import."}
                </T>
              </View>
              {source && !manual && (detect.format === "csv" || (multi && file)) ? (
                <Button title="Not right? Map columns yourself" size="sm" variant="ghost" icon={Columns3} loading={detectM.isPending} onPress={mapByHand} />
              ) : null}
              {manual ? <Button title="Recognise automatically" size="sm" variant="ghost" loading={detectM.isPending} onPress={() => file && detectM.mutate({ file })} /> : null}
              <ErrorNote error={detectM.error} />
            </Card>

            <Card style={{ padding: 16 }}>
              {multi ? (
                <>
                  {shared && (
                    <>
                      {(detect.people?.length ?? 0) > 1 && <Field label="You are" hint="Only your share counts as spending.">
                        <Select value={detect.me ?? null} options={(detect.people ?? []).map((p) => ({ value: p, label: p }))} onChange={(me) => me && detectM.mutate({ file, me })} placeholder="Choose…" title="You are" />
                      </Field>}
                      <Field label="Payments your bank doesn't show" hint="Payments you made for the group are matched with your bank bookings, so nothing counts twice.">
                        <Select
                          value={paidFrom}
                          options={[{ value: "", label: "Leave out and list them" }, ...own.map((o) => ({ value: String(o.id), label: `Book in ${o.name}` }))]}
                          onChange={(v) => setPaidFrom(v ?? "")}
                          title="Payments your bank doesn't show"
                        />
                      </Field>
                    </>
                  )}
                  <T v="small" tone="muted" style={{ marginBottom: 12 }}>
                    {shared
                      ? "Each group gets an account of its own. Its balance is what the others owe you, or what you owe them."
                      : `This file has ${detect.accounts?.length} account${detect.accounts?.length === 1 ? "" : "s"}. Choose where each one goes; categories, tags and notes from ${source} come along.`}
                  </T>
                  {shared && detect.complete === false ? (
                    <T v="small" tone="warn" style={{ marginBottom: 12 }}>
                      {`This file only has what you added yourself. Groups that don't end at 0 probably lack what the others paid, so they start on "Don't import". If a group is settled, say so, and the missing part is added.`}
                    </T>
                  ) : null}
                  {detect.accounts?.map((a) => (
                    <View key={a.key}>
                    <Field label={a.name} hint={`${a.count} transactions · ${date(a.first_date)} – ${date(a.last_date)}${a.iban_last4 ? ` · IBAN ending ${a.iban_last4}` : ""}${detect.synced_from?.[fgMap[a.key]] ? ` · Your bank sync covers this account from ${date(detect.synced_from[fgMap[a.key]])}; only older transactions are imported.` : ""}${a.balance ? ` · Balance in ${source}: ${money(a.balance, a.currency)}` : ""}`}>
                      <Select
                        value={fgMap[a.key] ?? "new"}
                        options={[{ value: "new", label: `+ New account “${a.name}”` }, ...own.map((o) => ({ value: String(o.id), label: o.name })), { value: "skip", label: "Don't import" }]}
                        onChange={(v) => v && setFgMap({ ...fgMap, [a.key]: v })}
                        title={a.name}
                      />
                    </Field>
                    {canSettle(detect, a) ? (
                      <ToggleRow
                        title="This group is settled"
                        subtitle={`Count the missing ${money(a.balance ?? "0", a.currency)} as my spending`}
                        value={settled.includes(a.key)}
                        onValueChange={(on) => settle(a.key, on)}
                      />
                    ) : null}
                    </View>
                  ))}
                  {detect.split_bookings ? (
                    <T v="caption" tone="faint">
                      {detect.split_bookings} split in {source}: imported as one transaction with the same parts.
                    </T>
                  ) : null}
                  {detect.split_parts_skipped ? (
                    <T v="caption" tone="faint">
                      {detect.split_parts_skipped} split parts don't add up to their booking and are left out; the booking itself is imported.
                    </T>
                  ) : null}
                </>
              ) : (
                <Field label="Into account" hint={detect.iban_last4 ? `Statement is for an account ending ${detect.iban_last4}.` : undefined}>
                  <Select value={accountId} options={accountOptions} onChange={(v) => (v === "new" ? setNewAccount(true) : setAccountId(v))} placeholder="Choose…" title="Into account" />
                </Field>
              )}
              {detect.format === "csv" && (manual || !source) && (
                <Field label="Remember this mapping as" hint="Next time a file with these columns is detected automatically.">
                  <Input value={profile} onChangeText={setProfile} placeholder="e.g. My bank CSV" />
                </Field>
              )}
              <ErrorNote error={run.error} />
              <Button
                title={`Import ${multi ? fgCount : (shown?.count ?? 0)} transactions`}
                variant="primary"
                size="lg"
                disabled={multi ? !fgCount || (shared && (!detect.me || plan.isFetching || !!plan.error)) : !accountId || !shown?.count}
                loading={run.isPending}
                onPress={() => run.mutate()}
              />
              <T v="caption" tone="faint" style={{ marginTop: 10 }}>
                {shared ? "Import the group again at any time: what changed in the app is updated here." : "Duplicates are skipped, transfers between your accounts are matched, and your rules run on everything new."}
              </T>
            </Card>

            {detect.format === "csv" && (manual || !source) && config && detect.header && (
              <Card>
                <CardHeader title="Columns" subtitle="We guessed these. Fix anything that looks off; the preview updates live." />
                <View style={{ paddingHorizontal: 16, paddingBottom: 8 }}>
                  {MAPPABLE.map(([key, label]) => (
                    <Field key={key} label={label}>
                      <Select
                        value={config.columns[key] !== undefined ? String(config.columns[key]) : null}
                        options={[{ value: "", label: "—" }, ...(detect.header ?? []).map((h, i) => ({ value: String(i), label: h || `Column ${i + 1}` }))]}
                        onChange={(v) => {
                          const cols = { ...config.columns };
                          if (!v) delete cols[key];
                          else cols[key] = Number(v);
                          setConfig({ ...config, columns: cols });
                        }}
                        placeholder="—"
                        title={label}
                      />
                    </Field>
                  ))}
                  <View style={{ flexDirection: "row", gap: 12 }}>
                    <Field label="Decimals" style={{ flex: 1 }}>
                      <Select
                        value={config.decimal}
                        options={[
                          { value: ",", label: "1.234,56" },
                          { value: ".", label: "1,234.56" },
                        ]}
                        onChange={(v) => v && setConfig({ ...config, decimal: v })}
                        title="Decimal separator"
                      />
                    </Field>
                    <Field label="Date format" style={{ flex: 1 }}>
                      <Select value={config.date_format} options={DATE_FORMATS.map((f) => ({ value: f, label: f.replaceAll("%", "") }))} onChange={(v) => v && setConfig({ ...config, date_format: v })} title="Date format" />
                    </Field>
                  </View>
                </View>
                <ToggleRow title="Amounts have the wrong sign" subtitle="Spending shows as positive" value={config.invert_amount} onValueChange={(invert_amount) => setConfig({ ...config, invert_amount })} />
              </Card>
            )}

            {shared ? (
              <PlanCard
                plan={fgCount && detect.me ? plan.data?.plan : undefined}
                loading={plan.isFetching}
                error={plan.error}
                hint={!detect.me ? "Choose who you are first." : !fgCount ? "Choose at least one group to import." : null}
                groups={(detect.accounts?.length ?? 0) > 1}
                paidFrom={own.find((o) => String(o.id) === paidFrom)?.name}
                onReject={(s) => s.bank && setRejected([...rejected, [s.id, s.bank.id]])}
              />
            ) : (
            <Card>
              <CardHeader title="Preview" subtitle={shown?.errors?.length ? `${shown.errors.length} rows can't be read` : "First rows as Tallied will see them"} />
              {shown?.preview.slice(0, PREVIEW_ROWS).map((p, i) => (
                <View key={i}>
                  {i > 0 && <Divider inset={16} />}
                  <View style={{ flexDirection: "row", paddingHorizontal: 16, paddingVertical: 10, gap: 12 }}>
                    <View style={{ flex: 1, minWidth: 0 }}>
                      <T weight="medium" numberOfLines={1}>
                        {p.counterparty ?? "–"}
                      </T>
                      <T v="caption" tone="muted" numberOfLines={1}>
                        {date(p.date)} · {p.description}
                      </T>
                    </View>
                    <View style={{ alignItems: "flex-end" }}>
                      <Money value={p.amount} currency={p.currency} signed colored />
                      {p.pending && (
                        <T v="caption" tone="warn">
                          pending
                        </T>
                      )}
                    </View>
                  </View>
                </View>
              ))}
              <View style={{ paddingHorizontal: 16, paddingBottom: 14 }}>
                {(shown?.count ?? 0) > PREVIEW_ROWS && (
                  <T v="caption" tone="faint">
                    The first {PREVIEW_ROWS} of {shown?.count} rows.
                  </T>
                )}
                {shown?.errors?.length ? (
                  <T v="caption" tone="neg">
                    {shown.errors.slice(0, 3).join(" · ")}
                  </T>
                ) : null}
              </View>
            </Card>
            )}
          </View>
        )}
        <ImportHistory />
        <NewAccount open={newAccount} onClose={() => setNewAccount(false)} onCreated={(a) => setAccountId(String(a.id))} />
      </Screen>
    </>
  );
}

const PLAN_ROWS = 20;

/** What importing shared expenses will do, entry by entry. */
function PlanCard({ plan, loading, error, hint, groups, paidFrom, onReject }: { plan?: PlanStep[]; loading: boolean; error: unknown; hint: string | null; groups: boolean; paidFrom?: string; onReject: (s: PlanStep) => void }) {
  const { c } = useTheme();
  const [all, setAll] = useState(false);
  const steps = sortPlan(plan ?? []);
  const missing = steps.filter((s) => s.action === "missing").length;
  return (
    <Card>
      <CardHeader
        title="What will happen"
        subtitle={hint ?? (plan ? (steps.length ? `Nothing is imported yet. ${missing ? `${missing} of ${steps.length} entries will be left out.` : "Every entry found its place."}` : "Nothing new: everything is imported already.") : "Comparing with your bank bookings…")}
      />
      {loading ? <ActivityIndicator color={c.accent} style={{ marginBottom: 8 }} /> : null}
      {hint ? null : <ErrorNote error={error} />}
      {steps.slice(0, all ? undefined : PLAN_ROWS).map((s, i) => (
        <View key={`${s.group}${s.id}`} style={{ opacity: loading ? 0.6 : 1 }}>
          {i > 0 && <Divider inset={16} />}
          <View style={{ flexDirection: "row", paddingHorizontal: 16, paddingVertical: 10, gap: 12 }}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <T weight="medium">{s.title || "No description"}</T>
              <T v="caption" tone="muted">
                {date(s.date)}
                {groups ? ` · ${s.group}` : ""}
              </T>
              <T v="caption" tone={s.action === "missing" ? "warn" : "muted"} style={{ marginTop: 2 }}>
                {planText(s, paidFrom)}
              </T>
              {s.bank ? (
                <>
                  <T v="caption" style={{ marginTop: 4 }}>
                    Bank: {s.bank.payee}, {date(s.bank.date)}, {s.bank.account}
                  </T>
                  <View style={{ flexDirection: "row" }}>
                    <Button title="Not this one" size="sm" variant="ghost" disabled={loading} onPress={() => onReject(s)} />
                  </View>
                </>
              ) : null}
            </View>
            <View style={{ alignItems: "flex-end" }}>
              <Money value={s.cost} currency={s.currency} />
              {(s.action === "linked" || s.action === "share" || s.action === "paid_from") && Number(s.mine) !== 0 ? (
                <T v="caption" tone="muted">
                  yours {money(s.mine ?? "0", s.currency)}
                </T>
              ) : null}
            </View>
          </View>
        </View>
      ))}
      {steps.length > PLAN_ROWS && !all ? <Button title={`Show all ${steps.length}`} size="sm" variant="ghost" onPress={() => setAll(true)} /> : null}
    </Card>
  );
}

function ImportHistory() {
  const { c } = useTheme();
  const batches = useQuery({ queryKey: ["transactions", "imports"], queryFn: () => get<Batch[]>("/imports", { limit: 500 }) });
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const [showUndone, setShowUndone] = useState(false);
  const undo = useMutation({
    mutationFn: async (ids: number[]) => {
      for (const id of ids) await del(`/imports/${id}`);
    },
    onSuccess: () => {
      refresh();
      toast("Import undone");
    },
    onError: () => refresh(),
  });
  const groups = groupBatches(batches.data ?? []);
  if (!groups.length) return null;
  const active = groups.filter((g) => g.active.length);
  const undone = groups.filter((g) => !g.active.length);
  return (
    <Card style={{ marginTop: 16 }}>
      <CardHeader
        title="Imports"
      />
      {!active.length && (
        <T v="small" tone="muted" style={{ paddingHorizontal: 16, paddingBottom: 8 }}>
          No active imports.
        </T>
      )}
      {(showUndone ? groups : active).map((g, i) => (
        <View key={g.key} style={!g.active.length ? { opacity: 0.5 } : undefined}>
          {i > 0 && <Divider inset={16} />}
          <View style={{ flexDirection: "row", alignItems: "center", paddingHorizontal: 16, paddingVertical: 10, gap: 10 }}>
            <View style={{ flex: 1, minWidth: 0 }}>
              <T numberOfLines={1}>{g.filename}</T>
              <T v="caption" tone="muted">
                {timeAgo(g.started_at)} · {g.importer}
                {g.ids.length > 1 ? ` · ${g.ids.length} accounts` : ""} · {g.created} new, {g.duplicates} known
              </T>
            </View>
            {g.active.length ? (
              <Button
                title="Undo"
                size="sm"
                variant="ghost"
                icon={Undo2}
                loading={undo.isPending && undo.variables?.[0] === g.active[0]}
                onPress={async () => {
                  if (await confirm("Undo this import?", "Its transactions are deleted.", "Undo")) undo.mutate(g.active);
                }}
              />
            ) : (
              <Badge>undone</Badge>
            )}
          </View>
        </View>
      ))}
      {undone.length > 0 && (
        <Pressable onPress={() => setShowUndone(!showUndone)} style={{ paddingHorizontal: 16, paddingVertical: 12, backgroundColor: alpha(c.surface2, 0.5) }}>
          <T v="caption" tone="muted">
            {showUndone ? "Hide undone imports" : `Show ${undone.length} undone`}
          </T>
        </Pressable>
      )}
    </Card>
  );
}
