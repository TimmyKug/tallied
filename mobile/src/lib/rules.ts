import type { Account, Rule } from "./types";

export const FIELDS: Record<string, string> = {
  payee: "Payee",
  description: "Description",
  any_text: "Any text",
  amount: "Amount",
  counterparty_iban: "Counterparty IBAN",
  account: "Account",
  type: "Type",
  category: "Category",
  tag: "Tag",
  creditor_id: "Creditor ID",
  mandate_id: "Mandate",
  notes: "Notes",
  date_day: "Day of month",
};
export const TEXT_OPS: Record<string, string> = { contains: "contains", not_contains: "doesn't contain", equals: "is", starts: "starts with", ends: "ends with", regex: "matches regex", is_empty: "is empty", not_empty: "is not empty" };
export const NUM_OPS: Record<string, string> = { equals: "=", gt: ">", gte: "≥", lt: "<", lte: "≤", between: "between" };
export const ACTIONS: Record<string, string> = {
  set_category: "Set category",
  transfer_to_account: "Transfer with",
  add_tag: "Add tag",
  remove_tag: "Remove tag",
  set_description: "Rename to",
  append_notes: "Add note",
  mark_reviewed: "Mark reviewed",
  clear_category: "Clear category",
};
export const NO_VALUE = new Set(["is_empty", "not_empty"]);
export const NO_ACTION_VALUE = new Set(["mark_reviewed", "clear_category"]);
export const isNum = (f: string) => f === "amount" || f === "date_day";

export type Draft = { id?: number; name: string; strict: boolean; stop_processing: boolean; active: boolean; triggers: Rule["triggers"]; actions: Rule["actions"] };
export const blankRule = (): Draft => ({
  name: "",
  strict: true,
  stop_processing: false,
  active: true,
  triggers: [{ field: "payee", op: "contains", value: "" }],
  actions: [{ type: "set_category", value: "" }],
});

export function describeRule(r: Pick<Rule, "triggers" | "actions" | "strict">, accounts?: Pick<Account, "id" | "name">[]) {
  const name = (x: Rule["actions"][number]) => (x.type === "transfer_to_account" ? (accounts?.find((a) => a.id === Number(x.value))?.name ?? "a deleted account") : x.value);
  const t = r.triggers
    .map((x) => `${FIELDS[x.field] ?? x.field} ${(isNum(x.field) ? NUM_OPS : TEXT_OPS)[x.op] ?? x.op}${x.value !== undefined && x.value !== "" ? ` “${Array.isArray(x.value) ? x.value.join("–") : x.value}”` : ""}`)
    .join(r.strict ? " and " : " or ");
  const a = r.actions.map((x) => `${(ACTIONS[x.type] ?? x.type).toLowerCase()}${x.value ? ` “${name(x)}”` : ""}`).join(", ");
  return { t, a };
}
