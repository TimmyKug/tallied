import assert from "node:assert/strict";
import { test } from "node:test";
import { groupBatches } from "./imports.ts";

test("groupBatches joins batches of one file", () => {
  const g = groupBatches([
    { id: 3, importer: "finanzguru", filename: "fg.xlsx", started_at: "2026-01-01T10:00:30Z", status: "done", stats: { created: 2, duplicates: 1 } },
    { id: 2, importer: "finanzguru", filename: "fg.xlsx", started_at: "2026-01-01T10:00:00Z", status: "undone", stats: { created: 5 } },
    { id: 1, importer: "csv", filename: "a.csv", started_at: "2026-01-01T09:00:00Z", status: "done", stats: { created: 1 } },
  ]);
  assert.equal(g.length, 2);
  assert.deepEqual(g[0].ids, [3, 2]);
  assert.deepEqual(g[0].active, [3]);
  assert.equal(g[0].created, 7);
  assert.equal(g[1].filename, "a.csv");
});
