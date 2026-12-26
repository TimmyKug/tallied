import assert from "node:assert/strict";
import { test } from "node:test";
import { rawText } from "./raw.ts";

test("text and XML stay as they came", () => {
  assert.equal(rawText(":61:2612251225C50,00N\n:86:166"), ":61:2612251225C50,00N\n:86:166");
  assert.equal(rawText({ list: "booked", camt: "<Ntry>\n  <Sts/>\n</Ntry>" }), "list: booked\ncamt:\n<Ntry>\n  <Sts/>\n</Ntry>");
});

test("fields one per line, nested data below its name", () => {
  assert.equal(rawText({ Betrag: "-3,00", Notiz: "", n: null }), "Betrag: -3,00\nNotiz:\nn:");
  assert.equal(rawText({ status: "PDNG", creditor: { name: "Shop" } }), 'status: PDNG\ncreditor:\n{\n  "name": "Shop"\n}');
});

test("the rows of a split booking are kept apart", () => {
  assert.equal(rawText([{ a: 1 }, { a: 2 }]), "a: 1\n\na: 2");
});
