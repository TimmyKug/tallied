import assert from "node:assert/strict";
import { test } from "node:test";
import { groupBatches } from "./imports.ts";

test("groupBatches joins batches of one file", () => {
  const g = groupBatches([
    { id: 3, importer: "finanzguru", filename: "fg.xlsx", started_at: "2026-01-01T10:00:30Z", status: "done", stats: { created: 2, duplicates: 1 }, file: { id: 7, size: 9 } },
    { id: 2, importer: "finanzguru", filename: "fg.xlsx", started_at: "2026-01-01T10:00:00Z", status: "undone", stats: { created: 5 }, file: { id: 7, size: 9 } },
    { id: 1, importer: "csv", filename: "a.csv", started_at: "2026-01-01T09:00:00Z", status: "done", stats: { created: 1 }, file: null },
  ]);
  assert.equal(g.length, 2);
  assert.deepEqual(g[0].ids, [3, 2]);
  assert.deepEqual(g[0].active, [3]);
  assert.equal(g[0].created, 7);
  assert.equal(g[1].filename, "a.csv");
});

test("groupBatches keeps two files of the same name apart", () => {
  const batch = { importer: "csv", filename: "export.csv", started_at: "2026-01-01T10:00:00Z", status: "done", stats: {} };
  const g = groupBatches([
    { ...batch, id: 2, file: { id: 2, size: 9 } },
    { ...batch, id: 1, file: { id: 1, size: 9 } },
  ]);
  assert.deepEqual(g.map((x) => x.file?.id), [2, 1]);
});
