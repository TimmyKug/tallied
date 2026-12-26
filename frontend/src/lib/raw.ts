// The data a bank or file sent for a transaction, as text to read and copy.

/** Text as it came; fields one per line, longer values (XML, nested data) below their name. */
export function rawText(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value) && value.every((v) => v && typeof v === "object")) return value.map(rawText).join("\n\n");
  if (!value || typeof value !== "object" || Array.isArray(value)) return JSON.stringify(value);
  return Object.entries(value)
    .map(([k, v]) => {
      const text = v && typeof v === "object" ? JSON.stringify(v, null, 2) : String(v ?? "");
      return text.includes("\n") ? `${k}:\n${text}` : `${k}: ${text}`.trimEnd();
    })
    .join("\n");
}
