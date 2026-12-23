import { useMutation, useQuery } from "@tanstack/react-query";
import { Eye, Play, Plus, Trash2, Wand2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { RuleSuggestions } from "@/components/RuleSuggestions";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, Dialog, Empty, ErrorNote, Field, Input, PageHeader, Select, Skeleton, Toggle } from "@/components/ui";
import { del, get, post, put } from "@/lib/api";
import { cx } from "@/lib/format";
import { categoryIndex, useAccounts, useCategories, useLedgerRefresh, useRuleSuggestions } from "@/lib/queries";
import type { Account, Rule } from "@/lib/types";

const FIELDS: Record<string, string> = {
  payee: "Payee",
  description: "Description",
  any_text: "Any text",
  amount: "Amount",
  counterparty_iban: "Counterparty IBAN",
  account: "Account",
  type: "Type",
  category: "Category",
  tag: "Tag",
  creditor_id: "Creditor ID",
  mandate_id: "Mandate",
  notes: "Notes",
  date_day: "Day of month",
};
const TEXT_OPS: Record<string, string> = { contains: "contains", not_contains: "doesn't contain", equals: "is", starts: "starts with", ends: "ends with", regex: "matches regex", is_empty: "is empty", not_empty: "is not empty" };
const NUM_OPS: Record<string, string> = { equals: "=", gt: ">", gte: "≥", lt: "<", lte: "≤", between: "between" };
const ACTIONS: Record<string, string> = {
  set_category: "Set category",
  transfer_to_account: "Transfer with",
  add_tag: "Add tag",
  remove_tag: "Remove tag",
  set_description: "Rename to",
  append_notes: "Add note",
  mark_reviewed: "Mark reviewed",
  clear_category: "Clear category",
};
const NO_VALUE = new Set(["is_empty", "not_empty"]);
const NO_ACTION_VALUE = new Set(["mark_reviewed", "clear_category"]);
const isNum = (f: string) => f === "amount" || f === "date_day";

type Draft = { id?: number; name: string; strict: boolean; stop_processing: boolean; active: boolean; triggers: Rule["triggers"]; actions: Rule["actions"] };
const blank = (): Draft => ({ name: "", strict: true, stop_processing: false, active: true, triggers: [{ field: "payee", op: "contains", value: "" }], actions: [{ type: "set_category", value: "" }] });

function describe(r: Pick<Rule, "triggers" | "actions" | "strict">, accounts?: Pick<Account, "id" | "name">[]) {
  const name = (x: Rule["actions"][number]) => (x.type === "transfer_to_account" ? (accounts?.find((a) => a.id === Number(x.value))?.name ?? "a deleted account") : x.value);
  const t = r.triggers
    .map((x) => `${FIELDS[x.field] ?? x.field} ${(isNum(x.field) ? NUM_OPS : TEXT_OPS)[x.op] ?? x.op}${x.value !== undefined && x.value !== "" ? ` “${Array.isArray(x.value) ? x.value.join("–") : x.value}”` : ""}`)
    .join(r.strict ? " and " : " or ");
  const a = r.actions.map((x) => `${(ACTIONS[x.type] ?? x.type).toLowerCase()}${x.value ? ` “${name(x)}”` : ""}`).join(", ");
  return { t, a };
}

export default function Rules() {
  const rules = useQuery({ queryKey: ["rules"], queryFn: () => get<Rule[]>("/rules") });
  const { data: accounts } = useAccounts();
  const suggestions = useRuleSuggestions();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [params, setParams] = useSearchParams();
  const from = params.get("from");
  useEffect(() => {
    if (!from) return;
    post<Draft>(`/rules/from-transaction/${from}`)
      .then((d) => setDraft({ ...blank(), ...d }))
      .finally(() => setParams({}, { replace: true }));
  }, [from, setParams]);
  // "Review rule" on a suggestion (here or on the overview): open it in the editor.
  const suggested = params.get("suggestion");
  useEffect(() => {
    if (!suggested || !suggestions.data) return;
    const s = suggestions.data.find((x) => x.account_id === Number(suggested));
    if (s) setDraft({ ...blank(), ...s.rule });
    setParams({}, { replace: true });
  }, [suggested, suggestions.data, setParams]);

  return (
    <div>
      <PageHeader
        title="Rules"
        subtitle="Teach Tallied once; it handles every matching transaction from then on."
        actions={<Button variant="primary" icon={Plus} onClick={() => setDraft(blank())}>New rule</Button>}
      />
      <RuleSuggestions className="mb-4" />
      {rules.isPending ? (
        <Skeleton className="h-48" />
      ) : !rules.data?.length ? (
        <Card>
          <Empty icon={Wand2} title="No rules yet" action={<Button variant="primary" onClick={() => setDraft(blank())}>Create a rule</Button>}>
            Rules categorise, tag and rename transactions automatically. Tip: open any transaction and choose “Make a rule”.
          </Empty>
        </Card>
      ) : (
        <Card>
          <ul className="divide-y divide-line/60">
            {rules.data.map((r) => {
              const { t, a } = describe(r, accounts);
              return (
                <li key={r.id}>
                  <button onClick={() => setDraft({ ...r })} className={cx("flex w-full items-start gap-4 px-5 py-4 text-left transition hover:bg-surface-2", !r.active && "opacity-50")}>
                    <span className="mt-0.5 inline-flex size-9 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent">
                      <Wand2 className="size-4" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center gap-2 font-medium">
                        {r.name}
                        {r.created_by !== "user" && <Badge>{r.created_by.replace("token:", "")}</Badge>}
                      </span>
                      <span className="mt-0.5 block text-sm text-muted">
                        <span className="text-faint">When </span>{t}<span className="text-faint"> → </span>{a}
                      </span>
                    </span>
                    <span className="num shrink-0 text-xs text-faint">{r.hits} hits</span>
                  </button>
                </li>
              );
            })}
          </ul>
        </Card>
      )}
      <RuleDialog draft={draft} onClose={() => setDraft(null)} />
    </div>
  );
}

function RuleDialog({ draft, onClose }: { draft: Draft | null; onClose: () => void }) {
  const [d, setD] = useState<Draft>(blank());
  useEffect(() => {
    if (draft) setD(draft);
  }, [draft]);
  const { data: cats } = useCategories();
  const idx = categoryIndex(cats);
  const { data: accounts } = useAccounts();
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const [preview, setPreview] = useState<{ transaction_id: number; description?: string; changes: Record<string, unknown> }[] | null>(null);
  useEffect(() => {
    setPreview(null);
  }, [draft]);

  const body = () => ({ name: d.name || "Untitled rule", strict: d.strict, stop_processing: d.stop_processing, active: d.active, triggers: d.triggers, actions: d.actions });
  const save = useMutation({
    mutationFn: () => (d.id ? put<Rule>(`/rules/${d.id}`, body()) : post<Rule>("/rules", body())),
    onSuccess: (r) => {
      refresh();
      setD((x) => ({ ...x, id: r.id }));
      return r;
    },
  });
  const run = useMutation({
    mutationFn: async (dry: boolean) => {
      const r = await save.mutateAsync();
      return post<{ transaction_id: number; description?: string; changes: Record<string, unknown> }[]>(`/rules/${r.id}/apply`, { dry_run: dry });
    },
    onSuccess: (res, dry) => {
      if (dry) setPreview(res);
      else {
        refresh();
        toast.ok(`Applied to ${res.length} transaction${res.length === 1 ? "" : "s"}`);
        onClose();
      }
    },
  });
  const remove = useMutation({ mutationFn: () => del(`/rules/${d.id}`), onSuccess: () => (refresh(), toast.ok("Rule deleted"), onClose()) });

  const setT = (i: number, patch: Partial<Rule["triggers"][number]>) => setD((x) => ({ ...x, triggers: x.triggers.map((t, j) => (j === i ? { ...t, ...patch } : t)) }));
  const setA = (i: number, patch: Partial<Rule["actions"][number]>) => setD((x) => ({ ...x, actions: x.actions.map((t, j) => (j === i ? { ...t, ...patch } : t)) }));

  return (
    <Dialog open={!!draft} onClose={onClose} title={d.id ? "Edit rule" : "New rule"} wide>
      <form className="space-y-5" onSubmit={(e) => (e.preventDefault(), save.mutate(undefined, { onSuccess: () => (toast.ok("Rule saved"), onClose()) }))}>
        <Field label="Name"><Input value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} placeholder="Streaming services" autoFocus /></Field>

        <div>
          <div className="mb-2 flex items-center gap-2 text-[13px] font-medium text-muted">
            When
            <Select value={d.strict ? "all" : "any"} onChange={(e) => setD({ ...d, strict: e.target.value === "all" })} className="h-8 w-auto">
              <option value="all">all</option>
              <option value="any">any</option>
            </Select>
            of these match
          </div>
          <div className="space-y-2">
            {d.triggers.map((t, i) => {
              const ops = isNum(t.field) ? NUM_OPS : TEXT_OPS;
              return (
                <div key={i} className="flex flex-wrap items-center gap-2 rounded-xl bg-surface-2 p-2 sm:flex-nowrap">
                  <Select value={t.field} onChange={(e) => setT(i, { field: e.target.value, op: isNum(e.target.value) ? "gt" : "contains" })} className="sm:w-44">
                    {Object.entries(FIELDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </Select>
                  <Select value={t.op} onChange={(e) => setT(i, { op: e.target.value })} className="sm:w-40">
                    {Object.entries(ops).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </Select>
                  {!NO_VALUE.has(t.op) && (
                    <Input value={String(t.value ?? "")} onChange={(e) => setT(i, { value: e.target.value })} placeholder={isNum(t.field) ? "0" : "text"} />
                  )}
                  {d.triggers.length > 1 && (
                    <button type="button" aria-label="Remove condition" onClick={() => setD({ ...d, triggers: d.triggers.filter((_, j) => j !== i) })} className="p-2 text-faint hover:text-ink"><X className="size-4" /></button>
                  )}
                </div>
              );
            })}
            <button type="button" onClick={() => setD({ ...d, triggers: [...d.triggers, { field: "description", op: "contains", value: "" }] })} className="text-sm text-accent hover:underline">+ Add condition</button>
          </div>
        </div>

        <div>
          <div className="mb-2 text-[13px] font-medium text-muted">Then</div>
          <div className="space-y-2">
            {d.actions.map((a, i) => (
              <div key={i} className="flex flex-wrap items-center gap-2 rounded-xl bg-surface-2 p-2 sm:flex-nowrap">
                <Select value={a.type} onChange={(e) => setA(i, { type: e.target.value, value: "" })} className="sm:w-44">
                  {Object.entries(ACTIONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </Select>
                {a.type === "set_category" ? (
                  <Select value={String(a.value ?? "")} onChange={(e) => setA(i, { value: e.target.value })}>
                    <option value="">Choose a category…</option>
                    {idx.sorted.map((c) => <option key={c.id} value={idx.fullName(c)}>{idx.fullName(c)}</option>)}
                  </Select>
                ) : a.type === "transfer_to_account" ? (
                  <Select value={String(a.value ?? "")} onChange={(e) => setA(i, { value: e.target.value })} aria-label="Account">
                    <option value="">Choose your account…</option>
                    {accounts?.map((x) => <option key={x.id} value={String(x.id)}>{x.name}</option>)}
                  </Select>
                ) : !NO_ACTION_VALUE.has(a.type) ? (
                  <Input value={String(a.value ?? "")} onChange={(e) => setA(i, { value: e.target.value })} />
                ) : (
                  <span className="flex-1" />
                )}
                {d.actions.length > 1 && (
                  <button type="button" aria-label="Remove action" onClick={() => setD({ ...d, actions: d.actions.filter((_, j) => j !== i) })} className="p-2 text-faint hover:text-ink"><X className="size-4" /></button>
                )}
              </div>
            ))}
            <button type="button" onClick={() => setD({ ...d, actions: [...d.actions, { type: "add_tag", value: "" }] })} className="text-sm text-accent hover:underline">+ Add action</button>
          </div>
        </div>

        <div className="flex flex-wrap gap-6 text-sm">
          <label className="flex items-center gap-2"><Toggle checked={d.active} onChange={(v) => setD({ ...d, active: v })} label="Active" /> Active</label>
          <label className="flex items-center gap-2"><Toggle checked={d.stop_processing} onChange={(v) => setD({ ...d, stop_processing: v })} label="Stop" /> Stop other rules after this one</label>
        </div>

        {preview && (
          <div className="rounded-2xl border border-line p-3">
            <div className="mb-2 text-sm font-medium">{preview.length ? `Would change ${preview.length} transaction${preview.length === 1 ? "" : "s"}` : "Matches nothing that would change."}</div>
            <ul className="max-h-40 space-y-1 overflow-y-auto text-xs text-muted">
              {preview.slice(0, 50).map((p) => (
                <li key={p.transaction_id} className="truncate">#{p.transaction_id} {p.description} → {Object.entries(p.changes).map(([k, v]) => `${k.replaceAll("_", " ")}: ${Array.isArray(v) ? v.join(", ") : v}`).join("; ")}</li>
              ))}
            </ul>
            <p className="mt-2 text-[11px] text-faint">Fields you edited by hand are never changed.</p>
          </div>
        )}

        <ErrorNote error={save.error || run.error} />
        <div className="flex flex-wrap gap-2">
          {d.id && <Button type="button" variant="danger" icon={Trash2} onClick={() => confirm("Delete this rule?") && remove.mutate()}>Delete</Button>}
          <div className="flex-1" />
          <Button type="button" icon={Eye} loading={run.isPending && run.variables === true} onClick={() => run.mutate(true)}>Preview</Button>
          <Button type="button" icon={Play} loading={run.isPending && run.variables === false} onClick={() => run.mutate(false)}>Save & apply to existing</Button>
          <Button variant="primary" type="submit" loading={save.isPending && !run.isPending}>Save</Button>
        </div>
      </form>
    </Dialog>
  );
}
