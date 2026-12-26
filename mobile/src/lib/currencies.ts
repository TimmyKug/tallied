// Adding up amounts in different currencies, with the server's exchange rates.

import { useQuery } from "@tanstack/react-query";
import { get } from "./api";
import { isOwn, mainCurrency } from "./format";
import { useAccounts } from "./queries";
import type { Currencies, CurrencyInfo } from "./types";
import { currencyChoices, totalInMain } from "./totals";

export const useCurrencies = () => useQuery({ queryKey: ["insights", "currencies"], queryFn: () => get<Currencies>("/insights/currencies") });

/** The sum of [amount, currency] in the main currency, and the currencies left out of it. */
export function useTotal(items: [string | number | null | undefined, string][]) {
  const { data, isPending } = useCurrencies();
  const { sum, missing } = totalInMain(items, data, mainCurrency());
  return { sum, missing: isPending ? [] : missing };
}

/** The currencies to choose from, those of the user's accounts first. */
export function useCurrencyChoices(value: string) {
  const { data: all = [] } = useQuery({ queryKey: ["currencies"], queryFn: () => get<CurrencyInfo[]>("/currencies"), staleTime: Infinity });
  const { data: accounts = [] } = useAccounts();
  return currencyChoices(all, [mainCurrency(), ...accounts.filter((a) => isOwn(a.type)).map((a) => a.currency)], value);
}
