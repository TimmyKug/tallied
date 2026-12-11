// Unit tests for pure helpers: `node --test src/lib/*.test.ts` (Node 22.18+ runs TypeScript).
import assert from "node:assert/strict";
import { test } from "node:test";
import { date, normaliseServer, parseAmount, relDays, relTime, timeAgo, todayIso } from "./format.ts";

test("parseAmount understands German and English input", () => {
  const cases: [string, string][] = [
    ["12,99", "12.99"],
    ["12.99", "12.99"],
    ["1.500", "1500"],
    ["1.500,00", "1500.00"],
    ["1,500.00", "1500.00"],
    ["1.234.567,89", "1234567.89"],
    [" 2 500,50 € ", "2500.50"],
    ["-40", "-40"],
    ["400", "400"],
    ["0,5", "0.5"],
  ];
  for (const [input, want] of cases) assert.equal(parseAmount(input), want, input);
});

test("parseAmount leaves nonsense for the server to reject", () => {
  assert.equal(parseAmount("lots"), "lots");
  assert.equal(parseAmount("1,2,3"), "1,2,3");
  assert.equal(parseAmount(""), "");
});

test("normaliseServer adds a scheme and strips /api", () => {
  assert.equal(normaliseServer("money.example.org/"), "https://money.example.org");
  assert.equal(normaliseServer("192.168.1.5:8000"), "http://192.168.1.5:8000");
  assert.equal(normaliseServer("nas.local:8000"), "http://nas.local:8000");
  assert.equal(normaliseServer("http://nas:8000/api"), "http://nas:8000");
  assert.equal(normaliseServer("https://a.b/c/"), "https://a.b/c");
});

test("todayIso is local YYYY-MM-DD", () => {
  assert.equal(todayIso(new Date(2026, 0, 5, 23, 59)), "2026-01-05");
});

test("relTime matches Intl.RelativeTimeFormat with numeric: auto", () => {
  const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  for (const unit of ["second", "minute", "hour", "day", "week", "month"] as const) {
    for (const n of [-14, -2, -1, 0, 1, 2, 30]) {
      const want = rtf.format(n, unit).replace("in 0 seconds", "now");
      assert.equal(relTime(n, unit), want, `${n} ${unit}`);
    }
  }
});

test("format helpers don't need Intl.RelativeTimeFormat (missing in Hermes)", () => {
  const saved = Intl.RelativeTimeFormat;
  // @ts-expect-error simulate Hermes
  delete Intl.RelativeTimeFormat;
  try {
    assert.equal(timeAgo(new Date(Date.now() - 3 * 3600_000).toISOString()), "3 hours ago");
    assert.match(relDays("2020-01-01"), /months ago$/);
  } finally {
    Intl.RelativeTimeFormat = saved;
  }
});

test("dates say the year when it isn't this one", () => {
  const thisYear = new Date().getFullYear();
  for (const style of ["day", "short"] as const) {
    assert.ok(date(`${thisYear - 1}-03-05`, style).includes(String(thisYear - 1)), style);
    assert.ok(!date(`${thisYear}-03-05`, style).includes(String(thisYear)), style);
  }
});
