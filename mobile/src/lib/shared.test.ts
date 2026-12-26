import assert from "node:assert/strict";
import { test } from "node:test";
import { type PlanStep, planText, sortPlan } from "./shared.ts";

const step = (s: Partial<PlanStep>): PlanStep => ({ id: "x", group: "g", action: "linked", date: "2026-05-01", title: "", currency: "EUR", cost: "1", ...s });

test("the plan lists what is left out first, then the newest", () => {
  const plan = [step({ id: "a" }), step({ id: "b", date: "2026-05-03" }), step({ id: "c", action: "missing", date: "2026-04-01" })];
  assert.deepEqual(sortPlan(plan).map((s) => s.id), ["c", "b", "a"]);
});

test("the plan says who paid whom back", () => {
  assert.match(planText(step({ action: "transfer", net: "20" })), /^You paid someone back/);
  assert.match(planText(step({ action: "transfer", net: "-20" })), /^You were paid back/);
});
