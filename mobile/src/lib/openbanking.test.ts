import assert from "node:assert/strict";
import { test } from "node:test";
import { bankReturn, bankReturnFromUrl, firstTime, foldName, smallLogo } from "./openbanking.ts";

test("reads a successful approval", () => {
  assert.deepEqual(bankReturnFromUrl("tallied://settings/banks?open_banking=7&open_banking_connected=1"), { id: 7, connected: true, error: null });
});

test("reads an error with spaces and punctuation", () => {
  assert.deepEqual(bankReturnFromUrl("tallied://settings/banks?open_banking=3&open_banking_error=The+bank+didn%27t+grant+access"), {
    id: 3,
    connected: false,
    error: "The bank didn't grant access",
  });
  assert.deepEqual(bankReturnFromUrl("tallied://settings/banks?open_banking_error=This+approval+link+is+no+longer+valid."), {
    id: null,
    connected: false,
    error: "This approval link is no longer valid.",
  });
});

test("ignores other URLs and params", () => {
  assert.equal(bankReturnFromUrl("tallied://settings/banks"), null);
  assert.equal(bankReturn({ foo: "1" }), null);
  assert.deepEqual(bankReturn({ open_banking: ["5"], open_banking_connected: "1" }), { id: 5, connected: true, error: null });
});

test("a return is handled once", () => {
  const r = { id: 9, connected: true, error: null };
  assert.ok(firstTime(r, 1000));
  assert.ok(!firstTime(r, 2000));
  assert.ok(firstTime(r, 200_000));
  assert.ok(firstTime({ id: 10, connected: true, error: null }, 200_001));
});

test("bank names compare without case or accents", () => {
  assert.equal(foldName("Sparkasse KölnBonn"), "sparkasse kolnbonn");
  assert.ok(foldName("Österreich Bank") < foldName("Postbank"));
});

test("asks Enable Banking for small logos and leaves other URLs alone", () => {
  assert.equal(smallLogo("https://enablebanking.com/brands/FI/Nordea/"), "https://enablebanking.com/brands/FI/Nordea/-/resize/96x/");
  assert.equal(smallLogo("https://enablebanking.com/brands/FI/Nordea/-/resize/50x/"), "https://enablebanking.com/brands/FI/Nordea/-/resize/50x/");
  assert.equal(smallLogo("https://example.com/logo.png"), "https://example.com/logo.png");
  assert.equal(smallLogo(null), null);
});
