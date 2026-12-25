import assert from "node:assert/strict";
import { test } from "node:test";
import type { Category, Split } from "../lib/types.ts";
import { linkCandidates, page, refundCandidates, SearchError } from "./search.ts";

const everyday = { id: 1, name: "Everyday", type: "asset" };
const savings = { id: 2, name: "Rainy Day", type: "asset" };
const cat = (id: number, name: string, parent_id: number | null = null) => ({ id, name, parent_id }) as Category;
const categories = [cat(1, "Eating out"), cat(2, "Restaurants", 1), cat(3, "Groceries")];
const tx = (id: number, date: string, amount: string, other: string, more: object = {}) =>
  ({
    id, group_id: id, group_total: amount, group_parts: 1, date, amount, currency: "EUR", type: "withdrawal",
    source: everyday, destination: { id: 10 + id, name: other, type: "expense" }, description: "Kartenzahlung", notes: "",
    category_id: null, budget_id: null, subscription_id: null, refund_of: null, refunds: [], refunded: "0", tags: [],
    pending: false, reviewed: false, counterparty_name: null, origins: [], ...more,
  }) as unknown as Split;
const bank = { kind: "connection", source: "fints", name: "Example Bank", at: null };
const file = { kind: "file", source: "csv", name: "export.csv", at: null };
const all = [
  tx(5, "2026-03-02", "0.1000", "Pho 99", { category_id: 2, tags: [{ id: 1, name: "Holiday" }] }),
  tx(4, "2026-03-01", "400.0000", "", { type: "transfer", destination: savings, description: "Sparrate" }),
  tx(3, "2026-02-28", "38.5000", "Everyday", { type: "deposit", source: { id: 9, name: "Urban Outfit", type: "revenue" }, destination: everyday }),
  tx(2, "2026-02-10", "0.2000", "City Supermarket", { category_id: 3, subscription_id: 7, origins: [file, bank] }),
  tx(1, "2025-12-31", "50.0000", "Urban Outfit", { origins: [file] }),
];
const lookup = { categories, subscriptions: [], budgets: [] };
const find = (q: string, opts = {}) => page(all, q, lookup, { limit: 50, offset: 0, ...opts });
const ids = (q: string, opts = {}) => find(q, opts).items.map((s) => s.id);

test("words, quotes and exclusion", () => {
  assert.deepEqual(ids("urban kartenzahlung"), [3, 1]);
  assert.deepEqual(ids('payee:"city super"'), [2]);
  assert.deepEqual(ids("-type:transfer -payee:urban"), [5, 2]);
  assert.throws(() => ids('payee:"city'), SearchError);
});

test("filters", () => {
  assert.deepEqual(ids("amount>=38,5 amount<400"), [3, 1]);
  assert.deepEqual(ids("after:2026-02-01 before:2026-03-01"), [3, 2]);
  assert.deepEqual(ids("date:2026-02"), [3, 2]);
  assert.deepEqual(ids("date:..2025"), [1]);
  assert.deepEqual(ids('category:"eating out"'), [5]);
  assert.deepEqual(ids('category:"Eating out / Restaurants"'), [5]);
  assert.deepEqual(ids("is:uncategorized -type:transfer"), [3, 1]);
  assert.deepEqual(ids("tag:holiday"), [5]);
  assert.deepEqual(ids("subscription:7"), [2]);
  assert.deepEqual(ids("account:2"), [4]);
  for (const bad of ["amount>x", "date:2026-13", "type:gift", "is:odd", "tag>a"]) assert.throws(() => ids(bad), SearchError);
});

test("where a transaction came from", () => {
  assert.deepEqual(ids("origin:file"), [2, 1]);
  assert.deepEqual(ids("origin:connection"), [2]);
  assert.deepEqual(ids("origin:file -origin:connection"), [1]);
  assert.deepEqual(ids("origin:manual"), [5, 4, 3]);
  assert.deepEqual([ids("origin:csv"), ids('origin:"example bank"')], [[2, 1], [2]]);
  assert.throws(() => ids("origin:"), SearchError);
});

test("totals are exact and seen from the account asked for", () => {
  assert.equal(find("amount<1").sum_out, "0.3000");
  assert.equal(find("type:transfer").sum_in, "400.0000");
  const everydayOnly = find("type:transfer", { accountId: 1 });
  assert.deepEqual([everydayOnly.sum_in, everydayOnly.sum_out], ["0.0000", "400.0000"]);
  const second = find("", { limit: 2, offset: 2 });
  assert.deepEqual([second.total, second.items.map((s) => s.id)], [5, [3, 2]]);
});

test("refund candidates fit the expense", () => {
  assert.deepEqual(refundCandidates(all, all[4]!, "", lookup).map((s) => s.id), [3]);
  assert.deepEqual(refundCandidates(all, all[2]!, "", lookup).map((s) => s.id), [1]);
  assert.deepEqual(refundCandidates(all, all[1]!, "", lookup), []);
});

test("each side of a linked transfer belongs to its own account", () => {
  const move = { type: "transfer", source: everyday, destination: savings };
  const out = tx(12, "2026-03-05", "70.0000", "", { ...move, side: "source", linked: { id: 13 } });
  const into = tx(13, "2026-03-06", "70.0000", "", { ...move, side: "destination", linked: { id: 12 } });
  const see = (q: string, accountId?: number) => page([into, out, ...all], q, lookup, { limit: 50, offset: 0, accountId });
  assert.deepEqual(see("is:linked", 1).items.map((s) => s.id), [12]);
  assert.deepEqual(see("account:2").items.map((s) => s.id), [13, 4]);
  assert.deepEqual([see("is:linked").sum_in, see("is:linked").sum_out], ["70.0000", "70.0000"]);
});

test("link candidates are the other direction in another account", () => {
  const back = tx(20, "2026-02-12", "0.2000", "", { type: "deposit", source: { id: 9, name: "Me", type: "revenue" }, destination: savings });
  const list = [back, ...all];
  assert.deepEqual(linkCandidates(list, all[3]!, "", lookup).map((s) => s.id), [20, 4]);
  assert.deepEqual(linkCandidates(list, back, "", lookup).map((s) => s.id), [2, 4, 5, 1]);
  assert.deepEqual(linkCandidates(list, all[2]!, "", lookup), []);
});
