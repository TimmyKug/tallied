export type Preview = { date: string; amount: string; currency: string; counterparty: string | null; description: string; pending: boolean };
export type CsvConfig = { delimiter: string; encoding: string; skip_rows: number; decimal: string; date_format: string; columns: Record<string, number>; description_columns: number[]; invert_amount: boolean };
export type FgAccount = { key: string; name: string; iban_last4: string | null; count: number; first_date: string; last_date: string; account_id: number | null; balance?: string | null; currency?: string; settled?: boolean };
export type Detect = {
  format: "csv" | "camt" | "mt940" | "finanzguru" | "firefly" | "splitwise" | "finanzgurusplit" | "tricount";
  /** The app or bank it was recognised as; null means the user has to check the columns. */
  source: string | null;
  accounts?: FgAccount[];
  split_parts_skipped?: number;
  /** Shared expenses: who is in the group, and which of them the user is (null: ask). */
  people?: string[];
  me?: string | null;
  /** false: the file lacks what the others added. */
  complete?: boolean;
  /** Firefly III: own account ID → first day its bank sync covers. */
  synced_from?: Record<string, string>;
  split_bookings?: number;
  filename: string;
  count: number;
  errors: string[];
  preview: Preview[];
  account_id: number | null;
  iban_last4: string | null;
  first_date: string | null;
  last_date: string | null;
  config?: CsvConfig;
  header?: string[];
  rows?: string[][];
  header_key?: string;
  profile_id?: number;
};
export type BalanceCheck = { account_id: number; account: string; date?: string; finanzguru?: string; tallied?: string; matches?: boolean; opening_set?: { from: string; to: string } };
export type ImportResult = {
  batch_id: number;
  total: number;
  created: number;
  duplicates: number;
  transfers_matched: number;
  split?: number;
  pending_replaced: number;
  errors: string[];
  balances?: BalanceCheck[];
  transfers_unpaired?: number;
  already_synced?: number;
  /** Shared expenses: payments the bank bookings don't show, so they were left out. */
  not_found?: { date: string; description: string; amount: string; currency: string }[];
  linked?: number;
  removed?: number;
  group_balances?: { account_id: number; account: string; currency: string; app: string; tallied: string }[];
};
export type Batch = { id: number; importer: string; filename: string | null; started_at: string; status: string; stats: Partial<ImportResult> };

export const MAPPABLE: [string, string][] = [
  ["date", "Date"],
  ["value_date", "Value date"],
  ["amount", "Amount"],
  ["debit", "Debit (out)"],
  ["credit", "Credit (in)"],
  ["counterparty", "Payee / payer"],
  ["payee", "Payee (money out)"],
  ["payer", "Payer (money in)"],
  ["iban", "Counterparty IBAN"],
  ["description", "Description"],
  ["booking_text", "Booking text"],
  ["currency", "Currency"],
  ["category", "Category"],
  ["direction", "Debit/credit marker"],
  ["own_iban", "Your account's IBAN"],
];
export const DATE_FORMATS = ["%d.%m.%Y", "%d.%m.%y", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S"];
export const FORMAT_LABEL = { csv: "CSV", camt: "camt (ISO 20022)", mt940: "MT940", finanzguru: "Finanzguru export", firefly: "Firefly III export", splitwise: "Splitwise export", finanzgurusplit: "Finanzguru Split download", tricount: "Tricount group" } as const;

export type BatchGroup = { key: number; filename: string; importer: string; started_at: string; ids: number[]; active: number[]; created: number; duplicates: number };

/** One file import can create several batches (Finanzguru, Firefly III: one per account), so batches of the
 * same file started within two minutes of each other are shown and undone together. */
export function groupBatches(batches: Batch[]): BatchGroup[] {
  const groups: BatchGroup[] = [];
  for (const b of batches) {
    const name = b.filename ?? b.importer;
    const last = groups[groups.length - 1];
    const close = last && last.filename === name && last.importer === b.importer && Math.abs(new Date(last.started_at).getTime() - new Date(b.started_at).getTime()) < 120_000;
    const g = close ? last : { key: b.id, filename: name, importer: b.importer, started_at: b.started_at, ids: [], active: [], created: 0, duplicates: 0 };
    if (!close) groups.push(g);
    g.ids.push(b.id);
    if (b.status !== "undone") g.active.push(b.id);
    g.created += b.stats.created ?? 0;
    g.duplicates += b.stats.duplicates ?? 0;
  }
  return groups;
}
