import type { Account } from "./types";

export const ROLE_LABELS: Record<string, string> = {
  checking: "Checking account",
  savings: "Savings account",
  depot: "Investment depot",
  credit_card: "Credit card",
  loan: "Loan",
  cash_wallet: "Cash",
  other: "Other",
};

export const ACCOUNT_COLORS = ["#5eead4", "#a78bfa", "#fbbf24", "#f472b6", "#60a5fa", "#4ade80", "#fb923c", "#94a3b8"];

export function maskIban(iban: string | null) {
  if (!iban) return null;
  return `${iban.slice(0, 4)} ···· ${iban.slice(-4)}`;
}

export const ACCOUNT_GROUPS: { title: string; match: (a: Account) => boolean }[] = [
  { title: "Everyday", match: (a) => a.type === "asset" && (!a.role || a.role === "checking" || a.role === "other") },
  { title: "Savings & investments", match: (a) => a.type === "asset" && (a.role === "savings" || a.role === "depot") },
  { title: "Cards & loans", match: (a) => a.type === "liability" },
  { title: "Cash", match: (a) => a.type === "cash" },
];

export function typeForRole(role: string) {
  return role === "credit_card" || role === "loan" ? "liability" : role === "cash_wallet" ? "cash" : "asset";
}
