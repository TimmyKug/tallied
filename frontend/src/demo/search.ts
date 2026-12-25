// The search language of backend/tallied/domain/search.py, over transactions in memory.
// Keep the two in step.

import type { Category, Split, Subscription, TxPage } from "../lib/types.ts";

export class SearchError extends Error {}

type Lookup = { categories: Category[]; subscriptions: Subscription[]; budgets: { id: number; name: string }[] };
type Test = (s: Split) => boolean;

/** The accounts whose balance this booking changes: not the other one of a transfer that is
 *  one account's own booking (`side`). */
const sides = (s: Split) => (s.side ? [s[s.side]] : [s.source, s.destination]);

const OWN = ["asset", "liability", "cash"];
const KEYS = ["amount", "date", "after", "before", "category", "tag", "payee", "account", "type", "is", "has", "origin", "subscription", "budget", "id"];
const TYPES = ["withdrawal", "deposit", "transfer", "opening", "reconciliation"];

/** Whole numbers of 1/10000, so sums stay exact. */
const units = (v: string) => Math.round(Number(v) * 10_000);
const money = (n: number) => (n / 10_000).toFixed(4);

/** Split like a shell does: spaces separate, quotes keep together. */
function words(query: string): string[] {
  const out: string[] = [];
  let word = "";
  let started = false;
  let quote = "";
  for (let i = 0; i < query.length; i++) {
    const c = query[i]!;
    if (quote) {
      if (c === quote) quote = "";
      else if (c === "\\" && quote === '"' && /["\\]/.test(query[i + 1] ?? "")) word += query[++i];
      else word += c;
    } else if (c === '"' || c === "'") {
      quote = c;
      started = true;
    } else if (/\s/.test(c)) {
      if (started) out.push(word);
      word = "";
      started = false;
    } else {
      word += c === "\\" ? (query[++i] ?? "") : c;
      started = true;
    }
  }
  if (quote) throw new SearchError("unbalanced quotes: No closing quotation");
  if (started) out.push(word);
  return out;
}

function dateRange(value: string): [string, string] {
  const one = (v: string, end: boolean) => {
    const m = /^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$/.exec(v);
    const [y, mo, d] = m ? [Number(m[1]), Number(m[2] ?? (end ? 12 : 1)), m[3] ? Number(m[3]) : null] : [0, 0, null];
    const last = new Date(Date.UTC(y, mo, 0)).getUTCDate();
    const day = d ?? (end ? last : 1);
    if (!m || mo < 1 || mo > 12 || day < 1 || day > last) throw new SearchError(`bad date '${v}' (use YYYY, YYYY-MM or YYYY-MM-DD)`);
    return `${m[1]}-${String(mo).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
  };
  if (!value.includes("..")) return [one(value, false), one(value, true)];
  const [a, b] = value.split("..", 2) as [string, string];
  return [a ? one(a, false) : "0000", b ? one(b, true) : "9999"];
}

function condition(key: string | null, op: string, v: string, { categories, subscriptions, budgets }: Lookup): Test {
  const has = (text: string | null | undefined, part = v) => !!text && text.toLowerCase().includes(part.toLowerCase());
  const low = v.toLowerCase();
  if (key === null) return (s) => [s.description, s.notes, s.counterparty_name, s.source.name, s.destination.name].some((t) => has(t));
  if (key === "amount") {
    const n = v.trim() ? Number(v.replace(",", ".")) : NaN;
    if (Number.isNaN(n)) throw new SearchError(`bad amount '${v}'`);
    const want = Math.round(n * 10_000);
    if (op === ":") return (s) => units(s.amount) === want || units(s.group_total) === want;
    if (op === ">") return (s) => units(s.amount) > want;
    if (op === "<") return (s) => units(s.amount) < want;
    if (op === ">=") return (s) => units(s.amount) >= want;
    return (s) => units(s.amount) <= want;
  }
  if (op !== ":") throw new SearchError(`${key} only supports ':'`);
  switch (key) {
    case "date": {
      const [a, b] = dateRange(v);
      return (s) => s.date >= a && s.date <= b;
    }
    case "after": {
      const [a] = dateRange(v);
      return (s) => s.date >= a;
    }
    case "before": {
      const [a] = dateRange(v);
      return (s) => s.date < a;
    }
    case "category": {
      if (["none", "null", ""].includes(low)) return (s) => s.category_id === null;
      const names = low.split("/").map((p) => p.trim()).filter(Boolean);
      const parentName = (c: Category) => categories.find((p) => p.id === c.parent_id)?.name.toLowerCase();
      const ids = new Set(categories.filter((c) => c.name.toLowerCase() === names.at(-1) && (names.length < 2 || parentName(c) === names[0])).map((c) => c.id));
      // A parent category also matches its children.
      for (const c of categories) if (c.parent_id && ids.has(c.parent_id) && names.at(-1) !== c.name.toLowerCase()) ids.add(c.id);
      return (s) => s.category_id !== null && ids.has(s.category_id);
    }
    case "tag":
      return (s) => s.tags.some((t) => t.name.toLowerCase() === low);
    case "payee":
      return (s) => [s.source, s.destination].some((a) => !OWN.includes(a.type) && has(a.name));
    case "account":
      return (s) => sides(s).some((a) => OWN.includes(a.type) && (has(a.name) || String(a.id) === v));
    case "type":
      if (!TYPES.includes(low)) throw new SearchError(`unknown type '${v}'`);
      return (s) => s.type === low;
    case "is":
      if (low === "refund") return (s) => s.refund_of !== null;
      if (low === "refunded") return (s) => s.refunds.length > 0;
      if (low === "linked") return (s) => !!s.linked;
      if (low === "pending") return (s) => s.pending;
      if (low === "reviewed") return (s) => s.reviewed;
      if (low === "split") return (s) => s.group_parts > 1;
      // A refund counts with its expense, so it needs no category of its own.
      if (low === "uncategorized" || low === "uncategorised") return (s) => s.category_id === null && !s.refund_of;
      throw new SearchError(`unknown is:${v}`);
    case "has":
      if (v === "notes") return (s) => s.notes !== "";
      if (v === "tags") return (s) => s.tags.length > 0;
      if (v === "category") return (s) => s.category_id !== null;
      if (v === "attachment") return () => false;
      throw new SearchError(`unknown has:${v}`);
    case "origin":
      if (!low) throw new SearchError("origin: needs connection, file, manual or a name");
      if (low === "manual") return (s) => !s.origins.length;
      if (low === "connection" || low === "file") return (s) => s.origins.some((o) => o.kind === low);
      return (s) => s.origins.some((o) => o.source === low || has(o.name));
    case "subscription":
    case "budget": {
      if (key === "subscription" && /^\d+$/.test(v)) return (s) => s.subscription_id === Number(v);
      const ids = (key === "subscription" ? subscriptions : budgets).filter((x) => has(x.name)).map((x) => x.id);
      return (s) => ids.includes((key === "subscription" ? s.subscription_id : s.budget_id) ?? -1);
    }
    default:
      return (s) => s.id === Number(v);
  }
}

export function filter(query: string, lookup: Lookup): Test {
  const tests = words(query).map((word): Test => {
    const m = /^(-?)([a-z_]+)(:|>=|<=|>|<)([^]*)$/.exec(word);
    const known = m && KEYS.includes(m[2]!);
    const negate = known ? m[1] === "-" : word.startsWith("-") && word.length > 1;
    const test = known ? condition(m[2]!, m[3]!, m[4]!, lookup) : condition(null, ":", negate ? word.slice(1) : word, lookup);
    return negate ? (s) => !test(s) : test;
  });
  return (s) => tests.every((t) => t(s));
}

/** GET /transactions: `all` is already in list order. */
export function page(all: Split[], q: string, lookup: Lookup, opts: { accountId?: number; limit: number; offset: number }): TxPage {
  const id = opts.accountId;
  const test = filter(q, lookup);
  const found = all.filter((s) => (id === undefined || sides(s).some((a) => a.id === id)) && test(s));
  const mine = (a: Split["source"]) => (id === undefined ? OWN.includes(a.type) : a.id === id);
  let sumIn = 0;
  let sumOut = 0;
  for (const s of found) {
    if (s.side !== "source" && mine(s.destination)) sumIn += units(s.amount);
    else if (s.side !== "destination" && mine(s.source)) sumOut += units(s.amount);
  }
  return {
    items: found.slice(opts.offset, opts.offset + opts.limit),
    total: found.length,
    transactions: new Set(found.map((s) => s.group_id)).size,
    sum_in: money(sumIn),
    sum_out: money(sumOut),
    currency: "EUR", // all there is in the demo
    unconverted: [],
  };
}

/** GET /transactions/{id}/refund-candidates: same amount first, then the nearest date. */
export function refundCandidates(all: Split[], tx: Split, q: string, lookup: Lookup): Split[] {
  if (tx.type !== "withdrawal" && tx.type !== "deposit") return [];
  const test = filter(q, lookup);
  const net = (s: Split) => units(s.amount) - units(s.refunded);
  const room = net(tx);
  const fits = (s: Split) =>
    tx.type === "withdrawal" ? s.type === "deposit" && !s.refund_of && units(s.amount) <= room : s.type === "withdrawal" && net(s) >= room;
  const days = (s: Split) => Math.abs(Date.parse(s.date) - Date.parse(tx.date));
  return all
    .filter((s) => s.currency === tx.currency && fits(s) && test(s))
    .sort((a, b) => Number(units(b.amount) === room) - Number(units(a.amount) === room) || days(a) - days(b) || b.id - a.id)
    .slice(0, 20);
}

/** GET /transactions/{id}/link-candidates: same amount first, then the nearest date. */
export function linkCandidates(all: Split[], tx: Split, q: string, lookup: Lookup): Split[] {
  const test = filter(q, lookup);
  const free = (s: Split) => !s.linked && s.group_parts === 1 && !s.refund_of && !s.refunds.length;
  const can = (s: Split, side: "source" | "destination") =>
    s.type === "transfer" ? !s.side || s.side === side : s.type === (side === "source" ? "withdrawal" : "deposit");
  // The only record of a transfer with some other account can't be a side of this one.
  const pair = (out: Split, into: Split) =>
    can(out, "source") &&
    can(into, "destination") &&
    out.source.id !== into.destination.id &&
    (out.type !== "transfer" || out.destination.id === into.destination.id) &&
    (into.type !== "transfer" || into.source.id === out.source.id);
  const same = (s: Split) => Number(s.currency === tx.currency && units(s.amount) === units(tx.amount));
  const days = (s: Split) => Math.abs(Date.parse(s.date) - Date.parse(tx.date));
  if (!free(tx)) return [];
  return all
    .filter((s) => s.id !== tx.id && free(s) && (pair(tx, s) || pair(s, tx)) && test(s))
    .sort((a, b) => same(b) - same(a) || days(a) - days(b) || b.id - a.id)
    .slice(0, 20);
}
