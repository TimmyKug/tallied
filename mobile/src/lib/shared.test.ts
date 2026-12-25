import assert from "node:assert/strict";
import { test } from "node:test";
import { canSettle, type PlanStep, planText, sortPlan, startsSkipped } from "./shared.ts";

const step = (s: Partial<PlanStep>): PlanStep => ({ id: "x", group: "g", action: "linked", date: "2026-05-01", title: "", currency: "EUR", cost: "1", ...s });

test("the plan lists what is left out first, then the newest", () => {
  const plan = [step({ id: "a" }), step({ id: "b", date: "2026-05-03" }), step({ id: "c", action: "missing", date: "2026-04-01" })];
  assert.deepEqual(sortPlan(plan).map((s) => s.id), ["c", "b", "a"]);
});

test("the plan says who paid whom back", () => {
  assert.match(planText(step({ action: "transfer", net: "20" })), /^You paid someone back/);
  assert.match(planText(step({ action: "transfer", net: "-20" })), /^You were paid back/);
});

test("only unsettled groups of an incomplete file start skipped", () => {
  assert.equal(startsSkipped({ complete: false }, { balance: "12.00", account_id: null }), true);
  assert.equal(startsSkipped({ complete: false }, { balance: "0.00", account_id: null }), false);
  assert.equal(startsSkipped({ complete: false }, { balance: "12.00", account_id: 3 }), false);
  assert.equal(startsSkipped({ complete: true }, { balance: "12.00", account_id: null }), false);
});

test("only a group of an incomplete file that is owed money can be called settled", () => {
  assert.equal(canSettle({ complete: false }, { balance: "12.00" }), true);
  assert.equal(canSettle({ complete: false }, { balance: "-12.00" }), false);
  assert.equal(canSettle({ complete: true }, { balance: "12.00" }), false);
});
