import assert from "node:assert/strict";
import { test } from "node:test";
import { convertedText, netAmounts } from "./format.ts";
import { currencyChoices, totalInMain } from "./totals.ts";

test("totals convert other currencies and name those without a rate", () => {
  const fx = { main: "EUR", rates: { VND: "0.00004" } };
  assert.deepEqual(totalInMain([["10.00", "EUR"], ["250000", "VND"], [null, "USD"]], fx, "EUR"), { sum: 20, missing: [] });
  assert.deepEqual(totalInMain([["10.00", "EUR"], ["5", "USD"]], fx, "EUR"), { sum: 10, missing: ["USD"] });
  assert.deepEqual(totalInMain([["10.00", "EUR"], ["5", "VND"]], undefined, "EUR"), { sum: 10, missing: ["VND"] });
});

test("a day's bookings add up per currency", () => {
  const own = { id: 1, type: "asset" };
  const spent = (amount: string, currency: string) => ({ type: "withdrawal", amount, currency, source: own, destination: { id: 9 } });
  assert.deepEqual(netAmounts([spent("5", "EUR"), spent("250000", "VND"), spent("1.5", "EUR")]), [
    { currency: "EUR", amount: -6.5 },
    { currency: "VND", amount: -250000 },
  ]);
});

test("a foreign booking counts converted in its account", () => {
  const at = (id: number, type: string) => ({ id, type, name: "" });
  const eur = { type: "withdrawal", amount: "5", currency: "EUR", source: at(1, "asset"), destination: at(9, "expense") };
  const value = { account_id: 1, currency: "EUR", amount: "16", group_total: "32" };
  const usd = { ...eur, amount: "20", currency: "USD", in_accounts: [value] };
  assert.deepEqual(netAmounts([eur, usd], 1), [{ currency: "EUR", amount: -21 }]);
  assert.equal(netAmounts([eur, usd]).length, 2);
  assert.match(convertedText(usd)!, /^≈ .*16/);
  assert.match(convertedText(usd, 1, true)!, /^≈ .*32/);
  assert.equal(convertedText(eur, 1), null);
  const noRate = { ...usd, in_accounts: [{ ...value, amount: null, group_total: null }] };
  assert.equal(convertedText(noRate), null);
  assert.equal(netAmounts([eur, noRate], 1).length, 2);
});

test("currencies in use come first, and one that isn't in the list stays", () => {
  const all = [{ code: "CHF", name: "Swiss Franc" }, { code: "EUR", name: "Euro" }];
  assert.deepEqual(currencyChoices(all, ["EUR"], "BGN"), {
    mine: [{ value: "BGN", label: "BGN" }, { value: "EUR", label: "EUR · Euro" }],
    others: [{ value: "CHF", label: "CHF · Swiss Franc" }],
  });
});
