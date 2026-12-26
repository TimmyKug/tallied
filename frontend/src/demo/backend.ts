// Stands in for the server in the public demo: answers from responses recorded off a real
// instance (demo/record.mjs) and saves nothing.

import { ApiError } from "@/lib/api";
import { counterparty } from "@/lib/format";
import type { Account, BudgetStatus, Category, EventItem, Split, Subscription } from "@/lib/types";
import { linkCandidates, page, refundCandidates, SearchError } from "./search";

type Recording = { date: string; transactions: Split[]; responses: Record<string, unknown> };
let rec: Recording;

/** Load the recording and set the clock to its day, so "this month" always has data. */
export async function start() {
  const res = await fetch(`${import.meta.env.BASE_URL}data.json`);
  if (!res.ok) throw new Error(`demo data missing (${res.status})`);
  rec = await res.json();
  setDay(rec.date);
  // Recorded later in the day than it is here: not in the future, please.
  const hourAgo = new Date(Date.now() - 3_600_000).toISOString();
  for (const e of recorded<EventItem[]>("/events?limit=30")) if (e.created_at > hourAgo) e.created_at = hourAgo;
}

/** Shift the page's clock to `day`, keeping the visitor's time of day. */
function setDay(day: string) {
  const Real = Date;
  const now = new Real();
  const [y, m, d] = day.split("-").map(Number) as [number, number, number];
  const offset = new Real(y, m - 1, d, now.getHours(), now.getMinutes(), now.getSeconds()).getTime() - now.getTime();
  globalThis.Date = class extends Real {
    constructor(...args: unknown[]) {
      if (args.length) super(...(args as [number]));
      else super(Real.now() + offset);
    }
    static now() {
      return Real.now() + offset;
    }
  } as DateConstructor;
}

function recorded<T>(url: string): T {
  if (!(url in rec.responses)) throw new ApiError(404, "This isn't part of the demo.");
  return rec.responses[url] as T;
}

function transaction(id: string) {
  const s = rec.transactions.find((x) => x.id === Number(id));
  if (!s) throw new ApiError(404, "transaction not found");
  return s;
}

const lookup = () => ({
  categories: recorded<Category[]>("/categories"),
  subscriptions: recorded<Subscription[]>("/subscriptions"),
  budgets: recorded<BudgetStatus[]>("/budgets").map((b) => b.budget),
});

function read(url: string): unknown {
  const [path, query] = url.split("?") as [string, string?];
  const params = new URLSearchParams(query);
  const q = params.get("q") ?? "";
  const [, root, id, sub] = path.split("/");
  if (root === "transactions" && !id) {
    const account = params.get("account_id");
    return page(rec.transactions, q, lookup(), {
      accountId: account ? Number(account) : undefined,
      limit: Number(params.get("limit") ?? 50),
      offset: Number(params.get("offset") ?? 0),
    });
  }
  if (root === "transactions" && id) {
    const s = transaction(id);
    if (sub === "refund-candidates") return refundCandidates(rec.transactions, s, q, lookup());
    if (sub === "link-candidates") return linkCandidates(rec.transactions, s, q, lookup());
    if (sub === "raw") return [];
    if (!sub) return { id: s.group_id, title: s.group_title, created_by: "demo", created_at: s.created_at, splits: rec.transactions.filter((x) => x.group_id === s.group_id) };
  }
  if (root === "accounts" && id && !sub) {
    const a = recorded<Account[]>("/accounts").find((x) => x.id === Number(id));
    if (!a) throw new ApiError(404, "account not found");
    return a;
  }
  if (root === "accounts" && sub === "history") {
    const from = params.get("start") ?? "";
    return recorded<{ date: string }[]>(path).filter((p) => p.date >= from);
  }
  return recorded(url);
}

/** What "Make a rule" fills in. */
function ruleFrom(id: string) {
  const s = transaction(id);
  // By name, as the rule editor lists them.
  const all = recorded<Category[]>("/categories");
  const parent = all.find((c) => c.id === all.find((x) => x.id === s.category_id)?.parent_id);
  const category = s.category ? [parent, s.category].flatMap((c) => c?.name ?? []).join(" / ") : "";
  const payee = s.type === "transfer" ? s.description : counterparty(s);
  return {
    name: `${payee} → ${s.category?.name ?? "…"}`,
    triggers: [s.creditor_id ? { field: "creditor_id", op: "equals", value: s.creditor_id } : { field: "payee", op: "contains", value: payee }],
    actions: [{ type: "set_category", value: category }],
  };
}

export async function answer(method: string, url: string, json?: unknown): Promise<unknown> {
  // Callers may keep or change what they get, as with a real response.
  if (method === "GET") {
    try {
      return structuredClone(read(url));
    } catch (e) {
      throw e instanceof SearchError ? new ApiError(422, e.message) : e;
    }
  }
  const rule = /^\/rules\/from-transaction\/(\d+)$/.exec(url);
  if (rule) return ruleFrom(rule[1]!);
  if (url === "/events/read") {
    const ids = json as number[] | null;
    for (const e of recorded<EventItem[]>("/events?limit=30")) if (!ids || ids.includes(e.id)) e.read_at ??= new Date().toISOString();
    return undefined;
  }
  const error = new ApiError(403, "This is a demo, so changes aren't saved.");
  // Not every button shows its errors; ToastProvider shows this one for all of them.
  window.dispatchEvent(new CustomEvent("tallied:demo-readonly", { detail: error.message }));
  throw error;
}
