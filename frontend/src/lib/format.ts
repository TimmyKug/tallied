// Formatting helpers. Money arrives as decimal strings; we only convert to number for display.

const locale = navigator.language || "en";

const moneyFmt = new Map<string, Intl.NumberFormat>();
function fmt(currency: string, compact: boolean) {
  const key = `${currency}:${compact}`;
  let f = moneyFmt.get(key);
  if (!f) {
    f = new Intl.NumberFormat(locale, {
      style: "currency",
      currency,
      ...(compact
        ? { notation: "compact", maximumFractionDigits: 1 }
        : { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    });
    moneyFmt.set(key, f);
  }
  return f;
}

export function money(
  value: string | number | null | undefined,
  currency = "EUR",
  opts: { compact?: boolean; sign?: boolean } = {},
): string {
  if (value === null || value === undefined || value === "") return "–";
  const n = typeof value === "number" ? value : Number(value);
  const s = fmt(currency, !!opts.compact).format(n);
  return opts.sign && n > 0 ? `+${s}` : s;
}

export const toNum = (v: string | number | null | undefined) => (v == null ? 0 : Number(v));

export function date(iso: string | null | undefined, style: "short" | "long" | "day" = "short") {
  if (!iso) return "–";
  const d = new Date(iso.length === 10 ? `${iso}T12:00:00` : iso);
  if (style === "day") return d.toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" });
  if (style === "long") return d.toLocaleDateString(locale, { day: "numeric", month: "long", year: "numeric" });
  return d.toLocaleDateString(locale, { day: "numeric", month: "short" });
}

export function monthLabel(iso: string, long = false) {
  return new Date(`${iso.slice(0, 7)}-15T12:00:00`).toLocaleDateString(locale, {
    month: long ? "long" : "short",
    ...(long ? { year: "numeric" } : {}),
  });
}

export function relDays(iso: string): string {
  const today = new Date();
  today.setHours(12, 0, 0, 0);
  const d = new Date(`${iso}T12:00:00`);
  const days = Math.round((d.getTime() - today.getTime()) / 86400000);
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
  if (Math.abs(days) < 14) return rtf.format(days, "day");
  if (Math.abs(days) < 60) return rtf.format(Math.round(days / 7), "week");
  return rtf.format(Math.round(days / 30), "month");
}

export function timeAgo(iso: string): string {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
  if (s < 60) return rtf.format(-Math.round(s), "second");
  if (s < 3600) return rtf.format(-Math.round(s / 60), "minute");
  if (s < 86400) return rtf.format(-Math.round(s / 3600), "hour");
  return rtf.format(-Math.round(s / 86400), "day");
}

export const todayIso = () => new Date().toLocaleDateString("sv-SE");

export function isOwn(t: string) {
  return t === "asset" || t === "liability" || t === "cash";
}

/** Signed amount from the user's perspective: money out of own accounts is negative. */
export function signedAmount(s: { type: string; amount: string; source: { type: string } }) {
  const n = Number(s.amount);
  if (s.type === "transfer") return n;
  return isOwn(s.source.type) ? -n : n;
}

export function counterparty(s: { type: string; source: { name: string; type: string }; destination: { name: string } }) {
  if (s.type === "transfer") return `${s.source.name} → ${s.destination.name}`;
  return isOwn(s.source.type) ? s.destination.name : s.source.name;
}

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
