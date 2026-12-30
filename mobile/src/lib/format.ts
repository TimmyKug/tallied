// Formatting helpers (pure: no React Native imports, so `node --test` can run them).
// Money arrives as decimal strings; we only convert to number for display.

export const uiLocale = "en-GB";
const deviceLocale = (() => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().locale || "en";
  } catch {
    return "en";
  }
})();
let numberLocale = deviceLocale;

/** "de" / "en", or null for the phone's region. */
export function setNumberLocale(l: string | null) {
  numberLocale = l || deviceLocale;
  moneyFmt.clear();
}
export const getNumberLocale = () => numberLocale;

let main = "EUR";
/** The user's main currency, which totals are in: for amounts that don't come with their own. */
export const mainCurrency = () => main;
export function setMainCurrency(c: string | undefined) {
  main = c || "EUR";
}

const moneyFmt = new Map<string, Intl.NumberFormat>();
function fmt(currency: string, compact: boolean) {
  const key = `${currency}:${compact}`;
  let f = moneyFmt.get(key);
  if (!f) {
    try {
      f = new Intl.NumberFormat(numberLocale, {
        style: "currency",
        currency,
        // Otherwise as many decimals as the currency has: none for the dong or yen.
      ...(compact ? { notation: "compact", maximumFractionDigits: 1 } : {}),
      });
    } catch {
      f = new Intl.NumberFormat("en", { style: "currency", currency: "EUR" });
    }
    moneyFmt.set(key, f);
  }
  return f;
}

export function money(
  value: string | number | null | undefined,
  currency?: string | null,
  opts: { compact?: boolean; sign?: boolean } = {},
): string {
  if (value === null || value === undefined || value === "") return "–";
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n)) return "–";
  const s = fmt(currency || main, !!opts.compact).format(n);
  return opts.sign && n > 0 ? `+${s}` : s;
}

/** A typed amount as a plain decimal string ("1.500,00", "1,500.00", "1500" → "1500.00"-ish).
 *  With both separators the last one is the decimal point; a lone comma is decimal; dots in
 *  groups of three ("1.500") are thousands. Unparseable input is returned as typed so the
 *  server reports it. */
export function parseAmount(input: string): string {
  let s = input.trim().replace(/[\s €]/g, "");
  if (!s) return s;
  const lastComma = s.lastIndexOf(",");
  const lastDot = s.lastIndexOf(".");
  if (lastComma >= 0 && lastDot >= 0) {
    const dec = lastComma > lastDot ? "," : ".";
    s = s.split(dec === "," ? "." : ",").join("").replace(dec, ".");
  } else if (lastComma >= 0) {
    s = /^-?\d{1,3}(,\d{3})+$/.test(s) && !numberLocale.startsWith("de") ? s.replaceAll(",", "") : s.replace(",", ".");
  } else if (/^-?\d{1,3}(\.\d{3})+$/.test(s)) {
    s = s.replaceAll(".", "");
  }
  return /^-?\d+(\.\d+)?$/.test(s) ? s : input;
}

/** Decimal string → text for an input field, in the user's number format ("12.5" → "12,50"). */
export function amountInput(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return "";
  const n = Number(v);
  if (!Number.isFinite(n)) return String(v);
  return n.toLocaleString(numberLocale, { minimumFractionDigits: 2, maximumFractionDigits: 4, useGrouping: false });
}

export const count = (n: number) => n.toLocaleString(numberLocale);

export const toNum = (v: string | number | null | undefined) => (v == null ? 0 : Number(v));

const asDate = (iso: string) => new Date(iso.length === 10 ? `${iso}T12:00:00` : iso);

export function date(iso: string | null | undefined, style: "short" | "long" | "day" | "month" = "short") {
  if (!iso) return "–";
  const d = asDate(iso);
  // The year only when it isn't this one, so older bookings (imported history) say which year.
  const year = d.getFullYear() !== new Date().getFullYear() ? ({ year: "numeric" } as const) : {};
  if (style === "day") return d.toLocaleDateString(uiLocale, { weekday: "long", day: "numeric", month: "long", ...year });
  if (style === "long") return d.toLocaleDateString(uiLocale, { day: "numeric", month: "long", year: "numeric" });
  if (style === "month") return d.toLocaleDateString(uiLocale, { month: "long", year: "numeric" });
  return d.toLocaleDateString(uiLocale, { day: "numeric", month: "short", ...year });
}

export function monthLabel(iso: string, long = false) {
  return new Date(`${iso.slice(0, 7)}-15T12:00:00`).toLocaleDateString(uiLocale, {
    month: long ? "long" : "short",
    ...(long ? { year: "numeric" } : {}),
  });
}

type RelUnit = "second" | "minute" | "hour" | "day" | "week" | "month";

/** "in 3 days", "yesterday", "2 hours ago"…, like Intl.RelativeTimeFormat("en", { numeric: "auto" }).
 *  Written out because Hermes (the app's JavaScript engine on Android/iOS) has no RelativeTimeFormat. */
export function relTime(n: number, unit: RelUnit): string {
  if (n === 0) return unit === "second" ? "now" : unit === "day" ? "today" : `this ${unit}`;
  if (unit === "day" && n === 1) return "tomorrow";
  if (unit === "day" && n === -1) return "yesterday";
  if ((unit === "week" || unit === "month") && Math.abs(n) === 1) return `${n > 0 ? "next" : "last"} ${unit}`;
  const abs = Math.abs(n);
  const label = `${abs} ${unit}${abs === 1 ? "" : "s"}`;
  return n > 0 ? `in ${label}` : `${label} ago`;
}

export function relDays(iso: string): string {
  const today = new Date();
  today.setHours(12, 0, 0, 0);
  const d = new Date(`${iso}T12:00:00`);
  const days = Math.round((d.getTime() - today.getTime()) / 86400000);
  if (Math.abs(days) < 14) return relTime(days, "day");
  if (Math.abs(days) < 60) return relTime(Math.round(days / 7), "week");
  return relTime(Math.round(days / 30), "month");
}

export function timeAgo(iso: string): string {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return relTime(-Math.round(s), "second");
  if (s < 3600) return relTime(-Math.round(s / 60), "minute");
  if (s < 86400) return relTime(-Math.round(s / 3600), "hour");
  return relTime(-Math.round(s / 86400), "day");
}

/** Today as YYYY-MM-DD in local time. */
export function todayIso(d = new Date()) {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function monthsAgoIso(n: number) {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - n);
  return todayIso(d);
}

export function isOwn(t: string) {
  return t === "asset" || t === "liability" || t === "cash";
}

type InAccount = { account_id: number; currency: string; amount: string | null; group_total: string | null };
type Side = "source" | "destination" | null;

/** Which way a transfer went: 1 in, -1 out. A booking of one account only (`side`) has its own
 *  direction; one that stands for both accounts has it only as seen from `account`, else 0. */
export function transferSide(s: { type: string; side?: Side; source: { id: number }; destination: { id: number } }, account?: number): -1 | 0 | 1 {
  if (s.type === "transfer" && s.side) return s.side === "source" ? -1 : 1;
  if (s.type !== "transfer" || account === undefined || s.source.id === s.destination.id) return 0;
  return s.destination.id === account ? 1 : s.source.id === account ? -1 : 0;
}

/** Signed amount from the user's perspective: money out of own accounts is negative. Pass
 *  `account` where only that one is shown, for the direction of transfers (see `transferSide`). */
export function signedAmount(
  s: { type: string; amount: string; side?: Side; source: { id: number; type: string }; destination: { id: number } },
  account?: number,
) {
  const n = Number(s.amount);
  if (s.type === "transfer") return transferSide(s, account) < 0 ? -n : n;
  return isOwn(s.source.type) ? -n : n;
}

/** What a list's bookings add up to. Transfers count only in the list of one account. */
export function netAmount(splits: Parameters<typeof signedAmount>[0][], account?: number) {
  const sum = splits.reduce((a, s) => (s.type === "transfer" && (account === undefined || !transferSide(s, account)) ? a : a + signedAmount(s, account)), 0);
  return Math.round(sum * 10000) / 10000; // no leftovers of binary fractions where it adds up to 0
}

/** What a booking in another currency than its account's counts for in that account: `account`,
 *  or the first of its own. Undefined if it is in the account's currency. */
export const inAccount = (s: { in_accounts?: InAccount[] }, account?: number) =>
  s.in_accounts?.find((a) => account === undefined || a.account_id === account);

/** That value as shown next to the booked amount ("≈ -€18.40"), for the whole transaction if
 *  `whole`. It is approximate: the bank has its own rate. */
export function convertedText(s: Parameters<typeof signedAmount>[0] & { in_accounts?: InAccount[] }, account?: number, whole = false): string | null {
  const c = inAccount(s, account);
  const amount = whole ? c?.group_total : c?.amount;
  if (!c || amount == null) return null;
  return `≈ ${money(signedAmount({ ...s, amount }, account), c.currency, { sign: s.type !== "transfer" || transferSide(s, account) !== 0 })}`;
}

/** The same for bookings in several currencies: one sum for each, without those that add up to 0.
 *  In the list of one account, all in the account's currency where there is a rate. */
export function netAmounts(booked: (Parameters<typeof signedAmount>[0] & { currency: string; in_accounts?: InAccount[] })[], account?: number) {
  const splits = booked.map((s) => {
    const c = account === undefined ? undefined : inAccount(s, account);
    return c?.amount == null ? s : { ...s, amount: c.amount, currency: c.currency };
  });
  return [...new Set(splits.map((s) => s.currency))]
    .map((currency) => ({ currency, amount: netAmount(splits.filter((s) => s.currency === currency), account) }))
    .filter((x) => x.amount !== 0);
}

/** The account a search is limited to by its ID ("account:12", as the account page links to).
 *  The search looks for the number in names too, so not if another account has it in its name. */
export function searchedAccount(q: string, accounts: { id: number; name: string; type: string }[] = []): number | undefined {
  const terms = q.split(/\s+/).filter((t) => /^-?account:/i.test(t));
  const id = terms.length === 1 ? /^account:(\d+)$/i.exec(terms[0]!) : null;
  if (!id) return undefined;
  const found = accounts.filter((a) => isOwn(a.type) && (a.id === Number(id[1]) || a.name.includes(id[1]!)));
  return found.length === 1 && found[0]!.id === Number(id[1]) ? found[0]!.id : undefined;
}

export function counterparty(s: { type: string; source: { name: string; type: string }; destination: { name: string } }) {
  if (s.type === "transfer") return `${s.source.name} → ${s.destination.name}`;
  return isOwn(s.source.type) ? s.destination.name : s.source.name;
}

/** The user's own account of a split (the other side of the counterparty). */
export function ownAccount(s: { type: string; source: { name: string; type: string }; destination: { name: string } }) {
  return isOwn(s.source.type) ? s.source.name : s.destination.name;
}

export function initials(name: string) {
  return (
    name
      .replace(/[^\p{L}\p{N} ]/gu, "")
      .split(" ")
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0]?.toUpperCase())
      .join("") || "?"
  );
}

/** "https://x.example/" or "x.example:8000" → "https://x.example" / "http://x.example:8000" guess. */
export function normaliseServer(input: string): string {
  let s = input.trim().replace(/\/+$/, "");
  if (!s) return s;
  if (!/^https?:\/\//i.test(s)) {
    const local = /^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|[^.]+$|.*\.local(:|$))/i.test(s);
    s = `${local ? "http" : "https"}://${s}`;
  }
  return s.replace(/\/api$/i, "");
}

/** 1234567 → "1.2 MB" */
export function fileSize(bytes: number): string {
  if (bytes < 1000) return `${bytes} B`;
  if (bytes < 999_500) return `${Math.round(bytes / 1000)} KB`;
  return `${(bytes / 1e6).toFixed(1)} MB`;
}

/** A name to store a file under: no characters that mean something in a path or a URI. */
export const safeFileName = (name: string) => name.replace(/[/\\:*?"<>|#%\x00-\x1f]/g, "_").replace(/^\.+/, "") || "file";
