import assert from "node:assert/strict";
import { test } from "node:test";
import { safeNext } from "./next.ts";

test("after signing in, only pages of this site are opened", () => {
  assert.equal(safeNext("/oauth/authorize?client_id=https%3A%2F%2Fa.example%2Fc&x=1"), "/oauth/authorize?client_id=https%3A%2F%2Fa.example%2Fc&x=1");
  assert.equal(safeNext("/"), "/");
  for (const bad of [null, "", "transactions", "https://evil.example", "//evil.example", "/\\evil.example", "/\t/evil.example", "/x/..//evil.example", "javascript:alert(1)"]) {
    assert.equal(safeNext(bad), null, String(bad));
  }
});
