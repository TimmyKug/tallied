// Adding up amounts in different currencies, with the server's exchange rates.

import { useQuery } from "@tanstack/react-query";
import { get } from "./api";
import { mainCurrency } from "./format";
import type { Currencies } from "./types";
import { totalInMain } from "./totals";

export const useCurrencies = () => useQuery({ queryKey: ["insights", "currencies"], queryFn: () => get<Currencies>("/insights/currencies") });

/** The sum of [amount, currency] in the main currency, and the currencies left out of it. */
export function useTotal(items: [string | number | null | undefined, string][]) {
  const { data, isPending } = useCurrencies();
  const { sum, missing } = totalInMain(items, data, mainCurrency());
  return { sum, missing: isPending ? [] : missing };
}
