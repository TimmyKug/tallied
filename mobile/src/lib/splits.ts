// Dividing a transaction into parts. Pure helpers, shared by hand with the mobile app.

/** Whole ten-thousandths (what the server stores); null if it isn't an amount above zero. */
function units(v: string): number | null {
  if (!/^\d+(\.\d{1,4})?$/.test(v)) return null;
  const n = Math.round(Number(v) * 10_000);
  return n > 0 ? n : null;
}

/** What is left of `total` after the parts; empty or unreadable parts count as nothing. */
export function left(total: string, amounts: string[]): number {
  return ((units(total) ?? 0) - amounts.reduce((a, v) => a + (units(v) ?? 0), 0)) / 10_000;
}

/** The parts can be saved: each has an amount and together they are the whole transaction. */
export function complete(total: string, amounts: string[]): boolean {
  return amounts.length > 0 && amounts.every((v) => units(v) !== null) && left(total, amounts) === 0;
}

/** With two parts, typing one fills in the other. Returns null if there is nothing to fill in. */
export function counterpart(total: string, amounts: string[], edited: number): number | null {
  if (amounts.length !== 2 || units(amounts[edited] ?? "") === null) return null;
  const rest = left(total, [amounts[edited]!]);
  return rest > 0 ? rest : null;
}

type Part = { group_parts: number; group_id: number; group_title: string | null; description: string };

/** Whether a list shows the whole transaction above this part (its first one in the list). */
export function startsGroup(s: Part, previous: Part | undefined): boolean {
  return s.group_parts > 1 && previous?.group_id !== s.group_id;
}

/** A part's own text; the bank's text it was given at first belongs to the whole transaction. */
export function partText(s: Part): string {
  return s.group_parts > 1 && s.description === s.group_title ? "" : s.description;
}

type Booking = {
  type: string;
  side?: string | null;
  group_parts: number;
  refund_of: unknown;
  refunds: unknown[];
  source: { name: string };
  destination: { name: string };
};

/** The own account a booking belongs to. */
export function ownAccount(s: Pick<Booking, "type" | "side" | "source" | "destination">): string {
  return s.type === "deposit" || s.side === "destination" ? s.destination.name : s.source.name;
}

/** Can be one side of a transfer. Older servers send no `side` and can't link. */
export function linkable(s: Booking): boolean {
  return s.side !== undefined && s.group_parts === 1 && !s.refund_of && !s.refunds.length && ["withdrawal", "deposit", "transfer"].includes(s.type);
}
