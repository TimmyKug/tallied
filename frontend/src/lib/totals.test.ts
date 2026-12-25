import assert from "node:assert/strict";
import { test } from "node:test";
import { netAmounts } from "./format.ts";
import { totalInMain } from "./totals.ts";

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
