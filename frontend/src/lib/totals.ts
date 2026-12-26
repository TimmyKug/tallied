// Adding up amounts in different currencies (pure, so `node --test` can run it).

import type { Currencies, CurrencyInfo } from "./types";

export function totalInMain(items: [string | number | null | undefined, string][], fx: Pick<Currencies, "main" | "rates"> | undefined, main: string) {
  const missing = new Set<string>();
  let sum = 0;
  for (const [amount, currency] of items) {
    const n = Number(amount ?? 0);
    if (!n) continue;
    const rate = currency === (fx?.main ?? main) ? 1 : Number(fx?.rates[currency] ?? 0);
    if (rate) sum += n * rate;
    else missing.add(currency);
  }
  return { sum, missing: [...missing].sort() };
}

/** What a currency can be chosen from: `mine` and `value` first, then the rest by code. */
export function currencyChoices(all: CurrencyInfo[], mine: string[], value: string) {
  const names = new Map(all.map((c) => [c.code, c.name]));
  const first = [...new Set([...mine, value])].filter(Boolean).sort();
  const option = (code: string) => ({ value: code, label: names.has(code) ? `${code} · ${names.get(code)}` : code });
  return { mine: first.map(option), others: all.filter((c) => !first.includes(c.code)).map((c) => option(c.code)) };
}
