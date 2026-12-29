// Unit tests for pure helpers: `node --test src/lib/*.test.ts` (Node 22.18+ runs TypeScript).
import assert from "node:assert/strict";
import { test } from "node:test";
import { fileSize, netAmount, parseAmount, searchedAccount, signedAmount, transferSide } from "./format.ts";

test("parseAmount understands German and English input", () => {
  const cases: [string, string][] = [
    ["12,99", "12.99"],
    ["12.99", "12.99"],
    ["1.500", "1500"],
    ["1.500,00", "1500.00"],
    ["1,500.00", "1500.00"],
    ["1.234.567,89", "1234567.89"],
    [" 2 500,50 € ", "2500.50"],
    ["-40", "-40"],
    ["400", "400"],
    ["0,5", "0.5"],
  ];
  for (const [input, want] of cases) assert.equal(parseAmount(input), want, input);
});

test("parseAmount leaves nonsense for the server to reject", () => {
  assert.equal(parseAmount("lots"), "lots");
  assert.equal(parseAmount("1,2,3"), "1,2,3");
  assert.equal(parseAmount(""), "");
});

test("a transfer has a direction only from one account's side", () => {
  const giro = { id: 1, type: "asset" };
  const savings = { id: 2, type: "asset" };
  const shop = { id: 9, type: "expense" };
  const transfer = { type: "transfer", amount: "400.10", source: giro, destination: savings };
  const spent = { type: "withdrawal", amount: "0.20", source: giro, destination: shop };
  assert.deepEqual([transferSide(transfer, 1), transferSide(transfer, 2), transferSide(transfer, 3), transferSide(transfer)], [-1, 1, 0, 0]);
  assert.equal(transferSide(spent, 1), 0);
  assert.deepEqual([signedAmount(transfer, 1), signedAmount(transfer, 2), signedAmount(transfer), signedAmount(spent, 1)], [-400.1, 400.1, 400.1, -0.2]);
  assert.equal(netAmount([transfer, spent], 1), -400.3);
  assert.equal(netAmount([transfer, spent]), -0.2);
  // Each account's own booking keeps its direction in every list, but nothing was gained.
  const [out, into] = [{ ...transfer, side: "source" as const }, { ...transfer, side: "destination" as const, amount: "399" }];
  assert.deepEqual([signedAmount(out), signedAmount(into), signedAmount(into, 1)], [-400.1, 399, 399]);
  assert.equal(netAmount([out, into, spent]), -0.2);
  assert.equal(netAmount([out, spent], 1), -400.3);
});

test("searchedAccount finds the one account a search is limited to", () => {
  const accounts = [
    { id: 12, name: "Giro", type: "asset" },
    { id: 3, name: "Savings", type: "asset" },
    { id: 4, name: "Card 3", type: "liability" },
    { id: 5, name: "Shop", type: "expense" },
  ];
  assert.equal(searchedAccount("account:12", accounts), 12);
  assert.equal(searchedAccount("rewe account:12 after:2026-01-01", accounts), 12);
  for (const q of ["", "rewe", "-account:12", "account:everyday", "account:12 account:4", "account:3", "account:5", "account:99"]) assert.equal(searchedAccount(q, accounts), undefined, q);
});

test("fileSize", () => {
  assert.deepEqual([512, 1000, 24_600, 999_600, 1_234_567].map(fileSize), ["512 B", "1 KB", "25 KB", "1.0 MB", "1.2 MB"]);
});
