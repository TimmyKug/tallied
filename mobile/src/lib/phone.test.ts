import assert from "node:assert/strict";
import { test } from "node:test";
import { isPhone, normalizePhone } from "./phone.ts";

test("normalizePhone gives the international form", () => {
  assert.equal(normalizePhone("0151 23456789"), "+4915123456789");
  assert.equal(normalizePhone("+49 (151) 234-567.89"), "+4915123456789");
  assert.equal(normalizePhone("0043 660 1234567"), "+436601234567");
  assert.equal(normalizePhone("+4915123456789"), "+4915123456789");
});

test("isPhone accepts only numbers the server takes", () => {
  assert.ok(isPhone("0151 23456789"));
  assert.ok(!isPhone(""));
  assert.ok(!isPhone("0151 abc"));
  assert.ok(!isPhone("+49 1"));
});
