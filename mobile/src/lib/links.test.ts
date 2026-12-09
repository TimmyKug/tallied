import assert from "node:assert/strict";
import { test } from "node:test";
import { appRoute } from "./links.ts";

test("appRoute maps server links to app routes", () => {
  assert.equal(appRoute("/transactions/42"), "/tx/42");
  assert.equal(appRoute("/subscriptions/3"), "/subscriptions/3");
  assert.equal(appRoute("/transactions?q=is:uncategorized"), "/transactions?q=is:uncategorized");
  assert.equal(appRoute(null), null);
});
