import type { Origin } from "./types.ts";

// Import sources that are connections (backend/tallied/domain/origins.py); the rest are files.
const CONNECTIONS = ["enablebanking", "fints", "traderepublic"];

const FORMATS: Record<string, string> = {
  csv: "CSV or Excel file",
  camt: "camt file",
  mt940: "MT940 file",
  finanzguru: "Finanzguru export",
  firefly: "Firefly III export",
  splitwise: "Splitwise export",
  finanzgurusplit: "Finanzguru Split download",
  tricount: "Tricount link",
  fints: "Bank connection (FinTS)",
  enablebanking: "Bank connection (Enable Banking)",
  traderepublic: "Trade Republic connection",
};

/** Which kinds of origin a transaction has, for the marks in lists. */
export function originKinds(origins: Origin[] = []): Origin["kind"][] {
  return (["connection", "file"] as const).filter((k) => origins.some((o) => o.kind === k));
}

export const ORIGIN_TEXT = { connection: "From a connection", file: "Imported from a file" };

/** "Example Bank" with "Bank connection (FinTS)", or the file's name with its format. */
export function originLabel(o: Origin): { title: string; detail: string | null } {
  const format = FORMATS[o.source] ?? (o.kind === "file" ? "Imported file" : "Connection");
  return o.name ? { title: o.name, detail: format } : { title: format, detail: null };
}

/** Who set a field, for "import:<source>". */
export function importedBy(source: string) {
  return CONNECTIONS.includes(source.replace(/^import:/, "").split("-")[0]!) ? "the bank" : "the imported file";
}
