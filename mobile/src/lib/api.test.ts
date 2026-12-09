import assert from "node:assert/strict";
import { test } from "node:test";
import { qs } from "./api.ts";

test("qs encodes params without URLSearchParams", () => {
  assert.equal(qs(), "");
  assert.equal(qs({ q: "payee:bäcker & co", limit: 50, empty: "", none: undefined }), "?q=payee%3Ab%C3%A4cker%20%26%20co&limit=50");
  assert.equal(qs({ id: [1, 2] }), "?id=1&id=2");
});
