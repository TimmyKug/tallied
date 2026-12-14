/** 0151 2345678, 0049…, +49 (151) … → +491512345678: the form Trade Republic's login wants.
 *  A number without a country code is taken as German. */
export function normalizePhone(raw: string): string {
  return raw
    .replace(/[\s/().-]/g, "")
    .replace(/^00/, "+")
    .replace(/^0/, "+49");
}

/** Whether the number, once normalised, is one the server accepts. */
export function isPhone(raw: string): boolean {
  return /^\+\d{7,15}$/.test(normalizePhone(raw));
}
