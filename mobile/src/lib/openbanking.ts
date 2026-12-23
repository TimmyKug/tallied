/** Where the bank's approval page sends the app back to (the server's callback redirects here). */
export const BANK_RETURN_URL = "tallied://settings/banks";

export type BankReturn = {
  id: number | null;
  connected: boolean;
  error: string | null;
};

/** Reads the result the server put on the return URL (or on the screen's route params). */
export function bankReturn(params: Record<string, string | string[] | undefined>): BankReturn | null {
  const one = (k: string) => {
    const v = params[k];
    return Array.isArray(v) ? v[0] : v;
  };
  const error = one("open_banking_error") ?? null;
  const connected = one("open_banking_connected") === "1";
  if (!error && !connected) return null;
  const id = Number(one("open_banking"));
  return { id: Number.isFinite(id) && id > 0 ? id : null, connected, error };
}

/** The same, from the full URL an in-app browser session returned with. */
export function bankReturnFromUrl(url: string): BankReturn | null {
  const q = url.indexOf("?");
  if (q < 0) return null;
  const params: Record<string, string> = {};
  for (const part of url
    .slice(q + 1)
    .split("#")[0]
    .split("&")) {
    if (!part) continue;
    const [k, v = ""] = part.split("=");
    params[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, " "));
  }
  return bankReturn(params);
}

let handled: { key: string; at: number } | null = null;

/** True the first time a given return is seen: the in-app browser's result and the deep link
 * that opened the screen can both carry it, and the first sync must start only once. */
export function firstTime(r: BankReturn, now = Date.now()): boolean {
  const key = `${r.id}:${r.connected}:${r.error}`;
  if (handled && handled.key === key && now - handled.at < 120_000) return false;
  handled = { key, at: now };
  return true;
}

/** A bank name as compared for sorting and search: no case, no accents ("Köln" is "koln").
 * Plain comparison of these is far cheaper on a phone than `localeCompare`. */
export function foldName(name: string): string {
  return name
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "");
}

/** Enable Banking serves logos at full size; its image host shrinks them on request. */
export function smallLogo(url: string | null | undefined): string | null {
  if (!url) return null;
  return /^https:\/\/enablebanking\.com\/brands\/[^?#]*\/$/.test(url) && !url.includes("/-/") ? `${url}-/resize/96x/` : url;
}
