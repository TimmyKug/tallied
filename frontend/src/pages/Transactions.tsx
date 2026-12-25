import { keepPreviousData, useInfiniteQuery, useMutation } from "@tanstack/react-query";
import { CheckCheck, CircleHelp, Download, Merge, Plus, Search, Tag as TagIcon, Tags, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { DuplicatesBanner } from "@/components/DuplicatesBanner";
import { useToast } from "@/components/toast";
import { TxRow } from "@/components/TxRow";
import { CategoryPicker } from "@/components/TxFields";
import { TxSheet } from "@/components/TxSheet";
import { Button, Card, Dialog, Empty, ErrorNote, Field, Input, Money, PageHeader, Select, Skeleton } from "@/components/ui";
import { get, post } from "@/lib/api";
import { DEMO } from "@/lib/demo";
import { count, cx, date, isOwn, netAmounts, parseAmount, searchedAccount, todayIso } from "@/lib/format";
import { useAccounts, useLedgerRefresh, useResolveDuplicates } from "@/lib/queries";
import type { Split, TxPage } from "@/lib/types";

const CHIPS = [
  { label: "All", q: "" },
  { label: "Needs a category", q: "is:uncategorized -type:transfer" },
  { label: "Spending", q: "type:withdrawal" },
  { label: "Income", q: "type:deposit" },
  { label: "Transfers", q: "type:transfer" },
  { label: "From a file", q: "origin:file" },
  { label: "From a connection", q: "origin:connection" },
  { label: "Pending", q: "is:pending" },
  { label: "Not reviewed", q: "-is:reviewed" },
];

const PAGE = 60;

function useDebounced<T>(value: T, ms = 250) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export default function Transactions() {
  const [params, setParams] = useSearchParams();
  const urlQ = params.get("q") ?? "";
  const [draft, setDraft] = useState(urlQ);
  useEffect(() => {
    setDraft(urlQ);
  }, [urlQ]);
  const q = useDebounced(draft);
  const { data: accounts } = useAccounts();
  // One account's bookings: totals, transfers and their signs are seen from its side.
  const account = searchedAccount(q, accounts);
  useEffect(() => {
    if (q !== urlQ) setParams(q ? { q } : {}, { replace: true });
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps

  const query = useInfiniteQuery({
    queryKey: ["transactions", "list", q, account],
    queryFn: ({ pageParam }) => get<TxPage>("/transactions", { q, account_id: account, limit: PAGE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => (pages.length * PAGE < last.total ? pages.length * PAGE : undefined),
    placeholderData: keepPreviousData,
  });
  const items = useMemo(() => query.data?.pages.flatMap((p) => p.items) ?? [], [query.data]);
  const first = query.data?.pages[0];

  const byDay = useMemo(() => {
    const m = new Map<string, Split[]>();
    for (const s of items) m.set(s.date, [...(m.get(s.date) ?? []), s]);
    return [...m.entries()];
  }, [items]);

  // /transactions/:id (links in notifications) opens that transaction's sheet.
  const linked = Number(useParams().id) || null;
  const navigate = useNavigate();
  const [open, setOpenState] = useState<number | null>(linked);
  useEffect(() => {
    setOpenState(linked);
  }, [linked]);
  const setOpen = (id: number | null) => {
    setOpenState(id);
    if (id === null && linked) navigate("/transactions", { replace: true });
  };
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [adding, setAdding] = useState(false);
  const [help, setHelp] = useState(false);
  const toggle = (id: number) =>
    setSelected((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  useEffect(() => {
    setSelected(new Set());
  }, [q]);

  return (
    <div>
      <PageHeader
        title="Transactions"
        subtitle={first ? `${count(first.transactions)} transactions` : " "}
        actions={
          <>
            {!DEMO && (
              <Button
                variant="ghost"
                icon={Download}
                aria-label="Export as CSV"
                title={q ? "Export these transactions as CSV" : "Export all transactions as CSV"}
                onClick={() => window.location.assign(`/api/export/transactions.csv?q=${encodeURIComponent(q)}`)}
              />
            )}
            <Button variant="primary" icon={Plus} onClick={() => setAdding(true)}>
              Add
            </Button>
          </>
        }
      />

      <DuplicatesBanner />

      <div className="sticky top-14 z-10 -mx-4 mb-4 bg-bg/85 px-4 pt-1 pb-3 backdrop-blur-xl sm:-mx-6 sm:px-6 lg:-mx-10 lg:px-10">
        <div className="relative">
          <Search className="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-faint" />
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Search: payee, words, or e.g. category:groceries amount>20 after:2026-01-01"
            className="h-12 w-full rounded-2xl border border-line bg-surface pr-20 pl-10 text-sm shadow-card outline-none placeholder:text-faint focus:border-accent focus:ring-4 focus:ring-[var(--ring)]"
          />
          <div className="absolute top-1/2 right-2 flex -translate-y-1/2 items-center">
            {draft && (
              <button aria-label="Clear search" onClick={() => setDraft("")} className="rounded-lg p-1.5 text-faint hover:text-ink">
                <X className="size-4" />
              </button>
            )}
            <button aria-label="Search help" onClick={() => setHelp(true)} className="rounded-lg p-1.5 text-faint hover:text-ink">
              <CircleHelp className="size-4" />
            </button>
          </div>
        </div>
        <div className="mt-3 flex gap-2 overflow-x-auto pb-1">
          {CHIPS.map((c) => (
            <button
              key={c.label}
              onClick={() => setDraft(c.q)}
              className={cx(
                "h-8 shrink-0 rounded-full border px-3 text-[13px] font-medium transition",
                q === c.q ? "border-accent bg-accent-soft text-accent" : "border-line bg-surface text-muted hover:text-ink",
              )}
            >
              {c.label}
            </button>
          ))}
        </div>
        {first && q && (
          <div className="mt-2 flex gap-4 text-xs text-muted">
            <span>
              In <Money value={first.sum_in} currency={first.currency} className="font-medium text-pos" />
            </span>
            <span>
              Out <Money value={first.sum_out} currency={first.currency} className="font-medium text-neg" />
            </span>
            {!!first.unconverted?.length && <span className="text-warn">Without {first.unconverted.join(", ")}: no exchange rate</span>}
          </div>
        )}
      </div>

      <ErrorNote error={query.error} />

      {query.isPending ? (
        <Card className="space-y-3 p-5">
          {Array.from({ length: 8 }).map((_, i) => (
            <Skeleton key={i} className="h-12" />
          ))}
        </Card>
      ) : !items.length ? (
        <Card>
          <Empty icon={Search} title={q ? "Nothing matches" : "No transactions yet"}>
            {q ? "Try a broader search." : "Import a statement or connect a bank to get started."}
          </Empty>
        </Card>
      ) : (
        <div className={cx("space-y-4 transition-opacity", query.isFetching && !query.isFetchingNextPage && "opacity-60")}>
          {byDay.map(([day, splits]) => {
            const net = netAmounts(splits, account);
            return (
              <Card key={day} as="div" className="overflow-hidden">
                <div className="flex items-center justify-between border-b border-line/60 bg-surface-2/50 px-4 py-2 text-xs sm:px-5">
                  <span className="font-medium text-muted">{date(day, "day")}</span>
                  <span className="flex flex-wrap justify-end gap-x-3">
                    {net.map((n) => (
                      <Money key={n.currency} value={n.amount} currency={n.currency} signed className={cx("font-medium", n.amount > 0 ? "text-pos" : "text-muted")} />
                    ))}
                  </span>
                </div>
                <div className="divide-y divide-line/50">
                  {splits.map((s, i) => (
                    <TxRow
                      key={s.id}
                      s={s}
                      account={account}
                      previous={splits[i - 1]}
                      selected={selected.has(s.id)}
                      onClick={() => (selected.size ? toggle(s.id) : setOpen(s.id))}
                      checkbox={
                        <input
                          type="checkbox"
                          aria-label="Select"
                          checked={selected.has(s.id)}
                          onClick={(e) => e.stopPropagation()}
                          onChange={() => toggle(s.id)}
                          className={cx("size-4 shrink-0 accent-[var(--accent)]", !selected.size && "hidden sm:block sm:opacity-0 sm:group-hover:opacity-100")}
                        />
                      }
                    />
                  ))}
                </div>
              </Card>
            );
          })}
          {query.hasNextPage && (
            <div className="flex justify-center pt-2">
              <Button loading={query.isFetchingNextPage} onClick={() => query.fetchNextPage()}>
                Load more
              </Button>
            </div>
          )}
        </div>
      )}

      {selected.size > 0 && <BulkBar ids={[...selected]} onDone={() => setSelected(new Set())} />}
      <TxSheet id={open} account={account} onClose={() => setOpen(null)} />
      <AddTransaction open={adding} onClose={() => setAdding(false)} />
      <SearchHelp open={help} onClose={() => setHelp(false)} onPick={(x) => (setDraft(x), setHelp(false))} />
    </div>
  );
}

function BulkBar({ ids, onDone }: { ids: number[]; onDone: () => void }) {
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const [mode, setMode] = useState<"category" | "tag" | null>(null);
  const [tag, setTag] = useState("");
  const bulk = useMutation({
    mutationFn: (body: Record<string, unknown>) => post("/transactions/bulk", { ids, ...body }),
    onSuccess: () => {
      refresh();
      toast.ok(`Updated ${ids.length} transaction${ids.length === 1 ? "" : "s"}`);
      setMode(null);
      onDone();
    },
    onError: toast.error,
  });
  const merge = useResolveDuplicates();
  return (
    <div className="fixed inset-x-0 bottom-20 z-40 flex justify-center px-4 sm:bottom-6 lg:pl-64">
      <div className="animate-in w-full max-w-xl rounded-2xl border border-line bg-surface p-2 shadow-2xl">
        {mode === "category" && (
          <div className="border-b border-line p-2">
            <CategoryPicker autoFocus value={null} onPick={(c) => c && bulk.mutate(c.id ? { category_id: c.id } : { category_name: c.name })} />
          </div>
        )}
        {mode === "tag" && (
          <form className="flex gap-2 border-b border-line p-2" onSubmit={(e) => (e.preventDefault(), tag && bulk.mutate({ add_tags: [tag.replace(/^#/, "")] }))}>
            <Input autoFocus value={tag} onChange={(e) => setTag(e.target.value)} placeholder="Tag name" />
            <Button variant="primary" type="submit" loading={bulk.isPending}>
              Add
            </Button>
          </form>
        )}
        <div className="flex items-center gap-1">
          <span className="px-3 text-sm font-medium">{ids.length} selected</span>
          <div className="flex-1" />
          <Button size="sm" variant="ghost" icon={Tags} onClick={() => setMode(mode === "category" ? null : "category")}>
            Category
          </Button>
          <Button size="sm" variant="ghost" icon={TagIcon} onClick={() => setMode(mode === "tag" ? null : "tag")}>
            Tag
          </Button>
          <Button size="sm" variant="ghost" icon={CheckCheck} onClick={() => bulk.mutate({ reviewed: true })}>
            Reviewed
          </Button>
          {ids.length === 2 && (
            <Button
              size="sm"
              variant="ghost"
              icon={Merge}
              loading={merge.isPending}
              title="These two are the same booking"
              onClick={() =>
                confirm("Merge these two into one transaction? The one with more details stays and gets the other's category, tags and notes. This can't be undone.") &&
                merge.mutate(
                  { path: "/duplicates/merge", body: { transactions: [ids] } },
                  { onSuccess: () => (toast.ok("Merged"), onDone()), onError: toast.error },
                )
              }
            >
              Merge
            </Button>
          )}
          <Button size="sm" variant="ghost" icon={X} onClick={onDone} aria-label="Clear selection" />
        </div>
      </div>
    </div>
  );
}

function AddTransaction({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { data: accounts } = useAccounts();
  const own = (accounts ?? []).filter((a) => isOwn(a.type) && a.active);
  const [kind, setKind] = useState<"withdrawal" | "deposit" | "transfer">("withdrawal");
  const [form, setForm] = useState({ date: todayIso(), amount: "", account: "", other: "", counterparty: "", description: "" });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const create = useMutation({
    mutationFn: () => {
      const acct = Number(form.account || own[0]?.id);
      const split: Record<string, unknown> = { date: form.date, amount: parseAmount(form.amount), description: form.description };
      if (kind === "withdrawal") Object.assign(split, { source_id: acct, destination_name: form.counterparty || "Cash" });
      if (kind === "deposit") Object.assign(split, { destination_id: acct, source_name: form.counterparty || "Unknown" });
      if (kind === "transfer") Object.assign(split, { source_id: acct, destination_id: Number(form.other) });
      return post("/transactions", { splits: [split] });
    },
    onSuccess: () => {
      refresh();
      toast.ok("Transaction added");
      setForm((f) => ({ ...f, amount: "", counterparty: "", description: "" }));
      onClose();
    },
  });
  return (
    <Dialog open={open} onClose={onClose} title="New transaction">
      <form className="space-y-4" onSubmit={(e) => (e.preventDefault(), create.mutate())}>
        <div className="grid grid-cols-3 gap-1 rounded-xl bg-surface-2 p-1">
          {(["withdrawal", "deposit", "transfer"] as const).map((k) => (
            <button
              type="button"
              key={k}
              onClick={() => setKind(k)}
              className={cx("h-8 rounded-lg text-sm font-medium capitalize transition", kind === k ? "bg-surface text-ink shadow" : "text-muted")}
            >
              {k === "withdrawal" ? "Spending" : k === "deposit" ? "Income" : "Transfer"}
            </button>
          ))}
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Amount">
            <Input required inputMode="decimal" placeholder="0.00" value={form.amount} onChange={set("amount")} autoFocus />
          </Field>
          <Field label="Date">
            <Input type="date" required value={form.date} onChange={set("date")} />
          </Field>
        </div>
        <Field label={kind === "deposit" ? "Into" : "From"}>
          <Select value={form.account} onChange={set("account")}>
            {own.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </Select>
        </Field>
        {kind === "transfer" ? (
          <Field label="To">
            <Select required value={form.other} onChange={set("other")}>
              <option value="">Choose…</option>
              {own.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </Select>
          </Field>
        ) : (
          <Field label={kind === "deposit" ? "From (payer)" : "To (payee)"}>
            <Input value={form.counterparty} onChange={set("counterparty")} placeholder={kind === "deposit" ? "Employer" : "Shop"} />
          </Field>
        )}
        <Field label="Description">
          <Input value={form.description} onChange={set("description")} />
        </Field>
        <ErrorNote error={create.error} />
        <Button variant="primary" className="w-full" type="submit" loading={create.isPending}>
          Add transaction
        </Button>
      </form>
    </Dialog>
  );
}

const HELP: [string, string][] = [
  ["coffee", "Payee, description or notes contain “coffee”"],
  ["payee:rewe", "Counterparty name contains “rewe”"],
  ["category:groceries", "In this category (or its subcategories)"],
  ["tag:holiday", "Has the tag"],
  ["account:everyday", "Touches this account"],
  ["amount>50  amount<=10", "Compare amounts"],
  ["after:2026-01-01  before:2026-02-01", "Date range (also date:2026-03)"],
  ["type:withdrawal|deposit|transfer", "Kind of transaction"],
  ["is:uncategorized  is:pending  is:reviewed  is:split  is:refund  is:refunded  is:linked", "Flags"],
  ["has:notes  has:tags", "Has notes or tags"],
  ["origin:connection  origin:file  origin:manual", "Synced, imported from a file, or neither"],
  ["origin:finanzguru", "From this kind of source, or a file or connection with this name"],
  ["-payee:paypal", "Prefix any filter with - to exclude"],
];

function SearchHelp({ open, onClose, onPick }: { open: boolean; onClose: () => void; onPick: (q: string) => void }) {
  return (
    <Dialog open={open} onClose={onClose} title="Search like a pro" wide>
      <p className="mb-4 text-sm text-muted">Combine any of these; all must match.</p>
      <ul className="divide-y divide-line">
        {HELP.map(([ex, what]) => (
          <li key={ex} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
            <button onClick={() => onPick(ex.split("  ")[0])} className="rounded-lg bg-surface-2 px-2 py-1 font-mono text-[13px] text-accent hover:bg-surface-3">
              {ex}
            </button>
            <span className="text-sm text-muted">{what}</span>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}
