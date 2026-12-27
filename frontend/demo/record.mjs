// Records the API of a demo instance (`tallied demo`) for the public demo, which has no
// server. Run it on the server's day and time zone, right after creating the demo data:
//
//   node demo/record.mjs http://localhost:8000 dist-demo/data.json
//
// src/demo/backend.ts answers from the file. A page that reads something new from the API
// needs it added here; e2e/smoke.cjs with TALLIED_STATIC_DEMO=1 finds what is missing.

import { writeFile } from "node:fs/promises";

const [base = "http://localhost:8000", out = "dist-demo/data.json"] = process.argv.slice(2);

const login = await fetch(`${base}/api/auth/login`, {
  method: "POST",
  headers: { "Content-Type": "application/json", "X-Tallied-Client": "web" },
  body: JSON.stringify({ username: "demo", password: "demo-password" }),
});
if (!login.ok) throw new Error(`login failed (${login.status}): is this an instance with \`tallied demo\` data?`);
const cookie = login.headers.getSetCookie().map((c) => c.split(";")[0]).join("; ");

async function get(url) {
  const res = await fetch(`${base}/api${url}`, { headers: { cookie } });
  if (!res.ok) throw new Error(`GET ${url}: ${res.status} ${await res.text()}`);
  return res.json();
}

const iso = (d) => d.toLocaleDateString("sv-SE");
const now = new Date();
const [y, m] = [now.getFullYear(), now.getMonth()];
const today = iso(now);

const urls = [
  "/meta", "/auth/me", "/accounts", "/categories", "/tags", "/budgets", "/subscriptions", "/piggy-banks",
  "/rules", "/rules/suggestions", "/duplicates", "/events?limit=30", "/insights/dashboard", "/insights/currencies", "/currencies",
  "/insights/net-worth?months=12", "/insights/net-worth?months=24", "/insights/forecast?days=90",
  `/insights/cash-flow?start=${iso(new Date(y, m - 11, 1))}`, // Dashboard
];
// The ranges in Reports.tsx (presets).
for (const [start, end] of [
  [new Date(y, m, 1), now],
  [new Date(y, m - 1, 1), new Date(y, m, 0)],
  [new Date(y, m - 2, 1), now],
  [new Date(y, 0, 1), now],
  [new Date(y, m - 11, 1), now],
]) {
  const range = `start=${iso(start)}&end=${iso(end)}`;
  urls.push(...["cash-flow", "categories", "sankey"].map((r) => `/insights/${r}?${range}`), `/insights/payees?${range}&limit=10`);
}

const responses = {};
for (const url of urls) responses[url] = await get(url);
for (const a of responses["/accounts"].filter((a) => ["asset", "liability", "cash"].includes(a.type))) {
  responses[`/accounts/${a.id}/holdings`] = await get(`/accounts/${a.id}/holdings`);
  // From the first booking on; backend.ts cuts it to the chosen range.
  responses[`/accounts/${a.id}/history`] = await get(`/accounts/${a.id}/history?start=${iso(new Date(y - 9, m, 1))}`);
}

const transactions = [];
for (let total = 1; transactions.length < total; ) {
  const page = await get(`/transactions?limit=1000&offset=${transactions.length}`);
  if (!page.items.length) break;
  total = page.total;
  transactions.push(...page.items);
}
if (!transactions.length) throw new Error("no transactions recorded");

await writeFile(out, JSON.stringify({ date: today, transactions, responses }));
console.log(`${out}: ${transactions.length} transactions, ${Object.keys(responses).length} responses, as of ${today}`);
