/** Cancellation letters for subscriptions and contracts (German or English, plain text). */

export type LetterInput = {
  lang: "de" | "en";
  provider: string;
  name: string;
  address?: string;
  customerNumber?: string;
  mandateId?: string | null;
  contractEnd?: string | null;
  today?: Date;
};

const fmt = (d: Date, lang: "de" | "en") =>
  d.toLocaleDateString(lang === "de" ? "de-DE" : "en-GB", { day: "numeric", month: "long", year: "numeric" });

const isoDate = (iso: string) => new Date(`${iso}T12:00:00`);

export function cancellationLetter(i: LetterInput): { subject: string; body: string } {
  const today = i.today ?? new Date();
  const end = i.contractEnd ? isoDate(i.contractEnd) : null;
  const sender = [i.name, ...(i.address ? i.address.split("\n") : [])].map((l) => l.trim()).filter(Boolean);
  const refs: string[] = [];
  if (i.lang === "de") {
    if (i.customerNumber) refs.push(`Kundennummer: ${i.customerNumber}`);
    if (i.mandateId) refs.push(`Mandatsreferenz: ${i.mandateId}`);
    const when = end ? `fristgerecht zum ${fmt(end, "de")}, hilfsweise zum nächstmöglichen Zeitpunkt` : "fristgerecht zum nächstmöglichen Zeitpunkt";
    const subject = `Kündigung${i.customerNumber ? ` – Kundennummer ${i.customerNumber}` : ""}`;
    const body = [
      ...sender,
      "",
      i.provider,
      "",
      fmt(today, "de"),
      "",
      "Kündigung",
      ...(refs.length ? ["", ...refs] : []),
      "",
      "Sehr geehrte Damen und Herren,",
      "",
      `hiermit kündige ich meinen Vertrag ${when}.`,
      "",
      "Bitte bestätigen Sie mir die Kündigung und das Vertragsende schriftlich. Das erteilte SEPA-Lastschriftmandat widerrufe ich zum Vertragsende; bitte buchen Sie danach keine Beträge mehr ab.",
      "",
      "Mit freundlichen Grüßen",
      "",
      i.name,
    ].join("\n");
    return { subject, body };
  }
  if (i.customerNumber) refs.push(`Customer number: ${i.customerNumber}`);
  if (i.mandateId) refs.push(`Mandate reference: ${i.mandateId}`);
  const when = end ? `on ${fmt(end, "en")}, or failing that at the earliest possible date` : "at the earliest possible date";
  const subject = `Cancellation${i.customerNumber ? ` – customer number ${i.customerNumber}` : ""}`;
  const body = [
    ...sender,
    "",
    i.provider,
    "",
    fmt(today, "en"),
    "",
    "Cancellation",
    ...(refs.length ? ["", ...refs] : []),
    "",
    "Dear Sir or Madam,",
    "",
    `I hereby cancel my contract ${when}, observing the notice period.`,
    "",
    "Please confirm the cancellation and the end date in writing. I revoke the direct debit mandate as of the end of the contract; please make no further debits after that.",
    "",
    "Kind regards,",
    "",
    i.name,
  ].join("\n");
  return { subject, body };
}
