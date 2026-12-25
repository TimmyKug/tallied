export type PlanStep = {
  id: string;
  group: string;
  /** linked: my payment, found in the bank; share: someone else paid; missing: my payment, not found. */
  action: "linked" | "share" | "income" | "transfer" | "paid_from" | "missing" | "removed";
  date: string;
  title: string;
  currency: string;
  cost: string;
  /** What will count as my spending (below zero: as income). */
  mine?: string;
  net?: string;
  payer?: string | null;
  bank?: { id: number; date: string; payee: string; account: string } | null;
};

/** What the import will do with an entry, in words. */
export function planText(s: PlanStep, paidFrom?: string): string {
  switch (s.action) {
    case "linked":
      return "You paid. Only your share of this bank payment will count.";
    case "share":
      return `${s.payer ?? "Someone else"} paid. Your share will count as spending.`;
    case "income":
      return "Money the group got back.";
    case "transfer":
      return `${Number(s.net) > 0 ? "You paid someone back" : "You were paid back"}. This bank payment will become a transfer.`;
    case "paid_from":
      return `Not in your bank bookings. Will be booked in ${paidFrom ?? "the account you chose"}.`;
    case "missing":
      return "No bank payment fits, or several do. Will be left out.";
    case "removed":
      return "Changed or deleted in the app. The old version will be taken out.";
  }
}

/** Left-out entries first, then the newest. */
export function sortPlan(plan: PlanStep[]): PlanStep[] {
  return [...plan].sort((a, b) => Number(b.action === "missing") - Number(a.action === "missing") || b.date.localeCompare(a.date));
}

/** Groups to leave alone unless the user picks them: an incomplete file, and not settled. */
export function startsSkipped(d: { complete?: boolean }, a: { balance?: string | null; account_id: number | null }): boolean {
  return d.complete === false && !a.account_id && Number(a.balance ?? 0) !== 0;
}

/** Whether the user may say the group is settled: only then does the leftover mean something is missing. */
export function canSettle(d: { complete?: boolean }, a: { balance?: string | null }): boolean {
  return d.complete === false && Number(a.balance ?? 0) > 0;
}
