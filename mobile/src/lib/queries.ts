// TanStack Query client and hooks for the shared data most screens need.

import { focusManager, QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AppState, Platform } from "react-native";
import { del, get, patch, post, put } from "./api";
import { setMainCurrency } from "./format";
import type { Account, BudgetStatus, Category, Dashboard, Duplicates, EventItem, Goal, Group, Meta, Subscription, Tag, User, RuleSuggestion } from "./types";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: (n, e) => n < 2 && ![401, 403, 404].includes((e as { status?: number }).status ?? 0),
    },
  },
});

// Refetch stale data when the app comes back to the foreground.
if (Platform.OS !== "web") {
  AppState.addEventListener("change", (s) => focusManager.setFocused(s === "active"));
}

export const useMeta = () => useQuery({ queryKey: ["meta"], queryFn: () => get<Meta>("/meta"), staleTime: Infinity });
async function loadMe() {
  const me = await get<User>("/auth/me");
  setMainCurrency(me.currency);
  return me;
}
export const useMe = () => useQuery({ queryKey: ["me"], queryFn: loadMe });
export const useAccounts = () => useQuery({ queryKey: ["accounts"], queryFn: () => get<Account[]>("/accounts") });
export const useCategories = () =>
  useQuery({ queryKey: ["categories"], queryFn: () => get<Category[]>("/categories"), staleTime: 300_000 });
export const useTags = () => useQuery({ queryKey: ["tags"], queryFn: () => get<Tag[]>("/tags") });
export const useDashboard = () => useQuery({ queryKey: ["dashboard"], queryFn: () => get<Dashboard>("/insights/dashboard") });
export const useBudgets = () => useQuery({ queryKey: ["budgets"], queryFn: () => get<BudgetStatus[]>("/budgets") });
export const useGoals = () => useQuery({ queryKey: ["goals"], queryFn: () => get<Goal[]>("/piggy-banks") });
export const useSubscriptions = () => useQuery({ queryKey: ["subscriptions"], queryFn: () => get<Subscription[]>("/subscriptions") });
/** Rules Tallied offers to add, and saying no to one. Under "rules", so both refresh together. */
export const useRuleSuggestions = () => useQuery({ queryKey: ["rules", "suggestions"], queryFn: () => get<RuleSuggestion[]>("/rules/suggestions") });
export function useDismissSuggestion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (accountId: number) => post(`/rules/suggestions/${accountId}/dismiss`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rules"] }),
  });
}
export const useEvents = () =>
  useQuery({ queryKey: ["events"], queryFn: () => get<EventItem[]>("/events", { limit: 50 }), refetchInterval: 60_000 });

/** Invalidate everything that depends on transactions after a change. */
export function useLedgerRefresh() {
  const qc = useQueryClient();
  return () => {
    for (const k of ["transactions", "transaction", "dashboard", "accounts", "account", "budgets", "insights", "subscriptions", "duplicates", "events", "tags", "rules", "goals"])
      qc.invalidateQueries({ queryKey: [k] });
  };
}

/** Possible duplicates; checking compares all transactions, so not on every focus. */
export const useDuplicates = () =>
  useQuery({ queryKey: ["duplicates"], queryFn: () => get<Duplicates>("/duplicates"), staleTime: 300_000, refetchOnWindowFocus: false });

/** Merge, or mark as not the same: one call for the page's buttons. */
export function useResolveDuplicates() {
  const refresh = useLedgerRefresh();
  return useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) => post<{ merged?: number; accounts?: number; transactions?: number }>(path, body),
    onSuccess: refresh,
  });
}

export function useUpdateSplit() {
  const refresh = useLedgerRefresh();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number } & Record<string, unknown>) => patch<Group>(`/transactions/${id}`, body),
    onSuccess: refresh,
  });
}

/** Divide a transaction into parts (they replace the current ones; a single one undoes a split). */
export function useSplit() {
  const refresh = useLedgerRefresh();
  return useMutation({
    mutationFn: ({ id, parts }: { id: number; parts: Record<string, unknown>[] }) => put<Group>(`/transactions/${id}/split`, { parts }),
    onSuccess: refresh,
  });
}

/** Make two transactions the two sides of one transfer, or (`other` null) undo that. */
export function useLink() {
  const refresh = useLedgerRefresh();
  return useMutation({
    mutationFn: ({ id, other }: { id: number; other: number | null }) =>
      other === null ? del<Group>(`/transactions/${id}/link`) : put<Group>(`/transactions/${id}/link`, { other_id: other }),
    onSuccess: refresh,
  });
}

export function useDeleteSplit() {
  const refresh = useLedgerRefresh();
  return useMutation({ mutationFn: (id: number) => del(`/transactions/${id}`), onSuccess: refresh });
}

export function useMarkEventsRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids?: number[]) => post("/events/read", ids ?? null),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["events"] }),
  });
}

/** Category helpers: full names ("Parent / Child") and lookups. */
export function categoryIndex(cats: Category[] | undefined) {
  const byId = new Map((cats ?? []).map((c) => [c.id, c]));
  const fullName = (c: Category) => {
    const p = c.parent_id ? byId.get(c.parent_id) : undefined;
    return p ? `${p.name} / ${c.name}` : c.name;
  };
  const top = (c: Category | undefined): Category | undefined => (c?.parent_id ? top(byId.get(c.parent_id)) : c);
  const sorted = [...(cats ?? [])].sort((a, b) => fullName(a).localeCompare(fullName(b)));
  return { byId, fullName, top, sorted };
}
