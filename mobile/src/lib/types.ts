// API types (money values are decimal strings).

export type Money = string;
export type AccountType = "asset" | "liability" | "cash" | "expense" | "revenue";
export type TxType = "withdrawal" | "deposit" | "transfer" | "opening" | "reconciliation";

export interface User {
  id: number;
  username: string;
  name: string;
  is_admin: boolean;
  locale: string;
  timezone: string;
  currency: string;
  settings: Record<string, unknown>;
}

export interface Account {
  id: number;
  name: string;
  type: AccountType;
  role: string | null;
  iban: string | null;
  bic: string | null;
  currency: string;
  opening_balance: Money;
  opening_date: string | null;
  active: boolean;
  include_in_net_worth: boolean;
  group: string | null;
  color: string | null;
  icon: string | null;
  notes: string;
  default_category_id: number | null;
  aliases: string[];
  balance: Money | null;
  /** Set when the balance is the market value of a holdings snapshot from this day. */
  valued_at?: string | null;
}

export interface Position {
  id: number;
  isin: string;
  name: string;
  quantity: Money;
  price: Money | null;
  market_value: Money;
  currency: string;
  acquisition_price: Money | null;
  source: "fints" | "manual";
}

export interface Holdings {
  account_id: number;
  valuation_date: string | null;
  total: Money;
  positions: Position[];
  history: { date: string; value: Money }[];
}

export interface AccountRef {
  id: number;
  name: string;
  type: AccountType;
  iban?: string | null;
}

export interface Category {
  id: number;
  name: string;
  parent_id: number | null;
  color: string | null;
  icon: string | null;
  kind: string;
}

export interface Tag {
  id: number;
  name: string;
  color: string | null;
}

/** The other account's own booking of a transfer. */
export interface LinkedRef {
  id: number;
  date: string;
  amount: Money;
  currency: string;
  /** The account it belongs to. */
  account: string;
  description: string;
}

/** The other side of a refund link. */
export interface RefundRef {
  id: number;
  date: string;
  amount: Money;
  currency: string;
  payee: string;
  description: string;
}

/** A connection or an imported file that lists a transaction. */
export interface Origin {
  kind: "connection" | "file";
  /** fints, enablebanking, traderepublic, csv, camt, mt940, finanzguru, firefly, … */
  source: string;
  name: string | null;
  at: string | null;
}

/** One part of a transaction; most transactions have just one. */
export interface Split {
  id: number;
  group_id: number;
  /** The whole transaction, as booked. */
  group_total: Money;
  group_parts: number;
  group_title: string | null;
  order: number;
  type: TxType;
  date: string;
  value_date: string | null;
  amount: Money;
  currency: string;
  foreign_amount: Money | null;
  foreign_currency: string | null;
  /** What it counts for in its accounts that are in another currency; amounts are null without
   *  an exchange rate. Missing from older servers. */
  in_accounts?: { account_id: number; account: string; currency: string; amount: Money | null; group_total: Money | null }[];
  source: AccountRef;
  destination: AccountRef;
  description: string;
  notes: string;
  category_id: number | null;
  category: { id: number; name: string; color: string | null; icon: string | null } | null;
  budget_id: number | null;
  subscription_id: number | null;
  /** The expense this money came back for. */
  refund_of: RefundRef | null;
  refunds: RefundRef[];
  refunded: Money;
  /** The one account a transfer's booking belongs to; null (or missing from older servers) if
   *  it is the only one and counts for both. */
  side?: "source" | "destination" | null;
  linked?: LinkedRef | null;
  tags: Tag[];
  pending: boolean;
  reviewed: boolean;
  /** Where the whole transaction came from; empty if entered by hand. Missing from older servers. */
  origins?: Origin[];
  counterparty_name: string | null;
  counterparty_iban: string | null;
  end_to_end_id: string | null;
  mandate_id: string | null;
  creditor_id: string | null;
  provenance: Record<string, { by: string; locked: boolean; at?: string }>;
  extra: Record<string, unknown>;
  created_at: string;
}

export interface Group {
  id: number;
  title: string | null;
  created_by: string;
  created_at: string;
  splits: Split[];
}

export interface TxPage {
  items: Split[];
  /** Rows (parts), for paging. */
  total: number;
  /** Whole transactions. */
  transactions: number;
  sum_in: Money;
  sum_out: Money;
  /** What the sums are in: the main currency, or the one all matches are in. */
  currency?: string;
  /** Currencies left out of the sums, for lack of an exchange rate. */
  unconverted?: string[];
}

export interface Budget {
  id: number;
  name: string;
  period: string;
  amount: Money;
  currency: string;
  auto_budget: string;
  category_ids: number[];
  color: string | null;
  active: boolean;
}

export interface BudgetStatus {
  budget: Budget;
  period_start: string;
  period_end: string;
  available: Money;
  spent: Money;
  remaining: Money;
  percent: number;
  per_day_left: Money | null;
}

export type SubStatus = "detected" | "active" | "cancelled" | "dismissed";

export interface Subscription {
  id: number;
  name: string;
  status: SubStatus;
  counterparty_id: number | null;
  creditor_id: string | null;
  mandate_id: string | null;
  interval: string;
  amount_min: Money;
  amount_max: Money;
  currency: string;
  last_date: string | null;
  next_date: string | null;
  category_id: number | null;
  notice_period_days: number | null;
  contract_end: string | null;
  notes: string;
  evidence: { count?: number; first_date?: string; last_amounts?: string[] };
  monthly_cost: Money | null;
  cancellation_deadline: string | null;
}

/** A rule Tallied offers: other accounts keep paying this one by name. */
export type RuleSuggestion = { account_id: number; account_name: string; payee: string; count: number; total: string; currency: string; rule: Omit<Rule, "id" | "created_by" | "hits"> };

export interface Rule {
  id: number;
  name: string;
  group: string;
  order: number;
  active: boolean;
  strict: boolean;
  stop_processing: boolean;
  triggers: { field: string; op: string; value?: unknown }[];
  actions: { type: string; value?: unknown }[];
  created_by: string;
  hits: number;
}

export interface EventItem {
  id: number;
  type: string;
  title: string;
  body: string;
  data: Record<string, unknown>;
  link: string | null;
  created_at: string;
  read_at: string | null;
}

export type CurrencyInfo = { code: string; name: string };

/** Exchange rates into the main currency, what has none, and accounts none of whose bookings
 *  are in their currency. */
export interface Currencies {
  main: string;
  rates: Record<string, string>;
  as_of: string | null;
  unconverted: string[];
  mismatched_accounts: { id: number; name: string; currency: string; bookings: string[] }[];
}

export interface Dashboard {
  net_worth: Money;
  accounts: { id: number; name: string; type: AccountType; role: string | null; balance: Money; color: string | null; currency: string }[];
  month: { income: Money; expense: Money; prev_income: Money; prev_expense: Money; prev_income_full: Money; prev_expense_full: Money; uncategorised: number };
  budgets: { id: number; name: string; currency?: string; color: string | null; available: Money; spent: Money; remaining: Money; percent: number; per_day_left: Money | null; period_end: string }[];
  upcoming: Upcoming[];
  forecast: { lowest: { date: string; balance: Money }; end: ForecastPoint; points: ForecastPoint[] };
  top_categories: CategorySlice[];
  recent: Split[];
}

export interface Upcoming {
  date: string;
  currency?: string;
  name: string;
  amount: Money;
  subscription_id: number;
  status: SubStatus;
}

export interface ForecastPoint {
  date: string;
  balance: Money;
  low: Money;
  high: Money;
}

export interface CategorySlice {
  category_id: number | null;
  name: string;
  color: string | null;
  icon: string | null;
  total: Money;
  count: number;
  share: number;
}

export interface CashFlowPoint {
  period: string;
  income: Money;
  expense: Money;
  net: Money;
}

export interface Meta {
  name: string;
  version: string;
  fints_enabled: boolean;
  paperless_enabled: boolean;
  signup_open: boolean;
  scopes: Record<string, string>;
  event_types: Record<string, string>;
}

export type Goal = {
  id: number;
  name: string;
  target_amount: string;
  saved_amount: string;
  target_date: string | null;
  account_id: number | null;
  color: string | null;
  icon: string | null;
  monthly_needed: string | null;
};

/** The same booking or bank account known twice (GET /duplicates). */
export interface Duplicates {
  count: number;
  sure: number;
  accounts: { keep_id: number; keep: string; drop_id: number; drop: string; matched: number; overlap: number; sure: boolean }[];
  transactions: { a: Split; b: Split; days: number; sure: boolean }[];
}

/** One time a bank or file listed a transaction (GET /transactions/{id}/raw). */
export type RawData = {
  origin: Origin;
  pending: boolean;
  /** What the source sent, untouched; null if Tallied didn't keep it back then. */
  original: unknown;
  /** What Tallied read from it. */
  fields: Record<string, unknown>;
  /** The whole file it was in, if there is one and it was kept. */
  file: { batch_id: number; size: number } | null;
};
