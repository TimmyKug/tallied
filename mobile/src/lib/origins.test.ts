import assert from "node:assert/strict";
import { test } from "node:test";
import { importedBy, originKinds, originLabel } from "./origins.ts";
import type { Origin } from "./types.ts";

const bank: Origin = { kind: "connection", source: "fints", name: "Example Bank", at: "2026-12-01T10:00:00Z" };
const file: Origin = { kind: "file", source: "csv", name: "export.csv", at: "2026-12-02T10:00:00Z" };

test("a transaction can come from a file, a connection, both or neither", () => {
  assert.deepEqual(originKinds([file, file]), ["file"]);
  assert.deepEqual(originKinds([file, bank]), ["connection", "file"]);
  assert.deepEqual(originKinds([]), []);
  assert.deepEqual(originKinds(undefined), []); // a server that doesn't tell yet
});

test("origins are named by file or connection, else by their kind", () => {
  assert.deepEqual(originLabel(file), { title: "export.csv", detail: "CSV or Excel file" });
  assert.deepEqual(originLabel({ ...bank, name: null }), { title: "Bank connection (FinTS)", detail: null });
  assert.deepEqual(originLabel({ ...file, source: "new", name: null }), { title: "Imported file", detail: null });
});

test("a category from a file wasn't set by the bank", () => {
  assert.equal(importedBy("import:fints-camt"), "the bank");
  assert.equal(importedBy("import:finanzguru"), "the imported file");
});
