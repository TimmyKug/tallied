// Adding up amounts in different currencies (pure, so `node --test` can run it).

import type { Currencies } from "./types";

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
