import assert from "node:assert/strict";
import { test } from "node:test";
import { complete, counterpart, left, linkable, ownAccount, partText, startsGroup } from "./splits.ts";

test("parts must be the whole transaction, without rounding errors", () => {
  assert.equal(left("10.0000", ["7", "3"]), 0);
  assert.equal(left("0.30", ["0.1", "0.2"]), 0);
  assert.equal(left("10", ["7", ""]), 3);
  assert.equal(left("10", ["7", "4"]), -1);
  assert.ok(complete("0.30", ["0.1", "0.2"]));
  assert.ok(complete("10", ["10"]));
  assert.ok(!complete("10", ["10", ""]));
  assert.ok(!complete("10", ["10", "0"]));
  assert.ok(!complete("10", ["7", "2.99"]));
  assert.ok(!complete("10", ["12", "-2"]));
});

test("typing one of two parts gives the other", () => {
  assert.equal(counterpart("10.00", ["7", ""], 0), 3);
  assert.equal(counterpart("10.00", ["", "2.5"], 1), 7.5);
  assert.equal(counterpart("10.00", ["12", ""], 0), null);
  assert.equal(counterpart("10.00", ["x", ""], 0), null);
  assert.equal(counterpart("10.00", ["1", "2", ""], 0), null);
});

test("the whole transaction is shown once, above its parts", () => {
  const p = (group_id: number, group_parts: number) => ({ group_id, group_parts, group_title: "CARD", description: "CARD" });
  assert.ok(startsGroup(p(1, 2), undefined));
  assert.ok(!startsGroup(p(1, 2), p(1, 2)));
  assert.ok(startsGroup(p(1, 2), p(2, 2)));
  assert.ok(!startsGroup(p(1, 1), undefined));
  assert.equal(partText(p(1, 2)), "");
  assert.equal(partText({ ...p(1, 2), description: "Ride" }), "Ride");
  assert.equal(partText(p(1, 1)), "CARD");
});

test("which bookings can be a side of a transfer, and whose they are", () => {
  const [source, destination] = [{ name: "Giro" }, { name: "Savings" }];
  const s = { type: "transfer", side: null as string | null | undefined, group_parts: 1, refund_of: null, refunds: [], source, destination };
  assert.ok(linkable(s));
  for (const no of [{ side: undefined }, { group_parts: 2 }, { refund_of: {} }, { refunds: [{}] }, { type: "opening" }]) assert.ok(!linkable({ ...s, ...no }));
  assert.deepEqual([ownAccount(s), ownAccount({ ...s, side: "destination" }), ownAccount({ ...s, type: "deposit" })], ["Giro", "Savings", "Savings"]);
});
