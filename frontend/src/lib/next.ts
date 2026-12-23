// Where to go after signing in. Only a path on this site: a full URL (or "//host", which
// browsers treat as one) in the link could send people to a look-alike.
export function safeNext(next: string | null | undefined): string | null {
  if (!next || !next.startsWith("/")) return null;
  try {
    const url = new URL(next, "https://tallied.invalid");
    if (url.origin !== "https://tallied.invalid" || url.pathname.startsWith("//")) return null;
    return url.pathname + url.search + url.hash;
  } catch {
    return null;
  }
}
