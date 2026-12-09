// Fetch wrapper for the Tallied REST API. The app authenticates with an API token (Bearer),
// created at sign-in; see auth.tsx.

export class ApiError extends Error {
  status: number;
  detail?: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

type Params = Record<string, string | number | boolean | undefined | null | string[] | number[]>;

const config: { server: string; token: string | null; onUnauthorized?: () => void } = { server: "", token: null };

export function configureApi(server: string, token: string | null, onUnauthorized?: () => void) {
  config.server = server;
  config.token = token;
  config.onUnauthorized = onUnauthorized;
}

export const apiServer = () => config.server;
export const apiToken = () => config.token;

export function qs(params?: Params): string {
  if (!params) return "";
  // Encoded by hand: React Native's URLSearchParams doesn't implement every method.
  const parts: string[] = [];
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    for (const x of Array.isArray(v) ? v : [v]) parts.push(`${encodeURIComponent(k)}=${encodeURIComponent(String(x))}`);
  }
  return parts.length ? `?${parts.join("&")}` : "";
}

export function errorMessage(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) {
    // FastAPI validation errors
    return detail
      .map((d: { loc?: string[]; msg?: string }) => [d.loc?.slice(1).join("."), d.msg].filter(Boolean).join(": "))
      .join("; ");
  }
  if (status === 0) return "Can't reach the server. Check the address and your connection.";
  return `Request failed (${status})`;
}

export type ApiOpts = {
  params?: Params;
  json?: unknown;
  form?: FormData;
  /** Return the body as text (CSV export). */
  text?: boolean;
  /** Use this server/token instead of the configured ones (sign-in). */
  server?: string;
  token?: string | null;
  /** Send cookies (only during sign-in, before there is a token). */
  cookies?: boolean;
  signal?: AbortSignal;
};

export async function api<T = unknown>(method: string, path: string, opts: ApiOpts = {}): Promise<T> {
  const server = opts.server ?? config.server;
  const token = opts.token === undefined ? config.token : opts.token;
  // X-Tallied-Client: required by the server on cookie-authenticated writes (CSRF guard).
  const headers: Record<string, string> = { "X-Tallied-Client": "mobile", Accept: "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const init: RequestInit = { method, headers, credentials: opts.cookies ? "include" : "omit", signal: opts.signal };
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.json);
  } else if (opts.form) {
    init.body = opts.form;
  }
  let res: Response;
  try {
    res = await fetch(`${server}/api${path}${qs(opts.params)}`, init);
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, errorMessage(null, 0));
  }
  if (res.status === 204) return undefined as T;
  if (opts.text && res.ok) return (await res.text()) as T;
  const isJson = res.headers.get("content-type")?.includes("json");
  const body = isJson ? await res.json().catch(() => null) : null;
  if (!res.ok) {
    if (res.status === 401 && token && opts.token === undefined) config.onUnauthorized?.();
    throw new ApiError(res.status, errorMessage(body?.detail, res.status), body?.detail);
  }
  if (!isJson && res.ok && !opts.text) {
    // A 200 that isn't JSON: most likely not a Tallied server (or a login portal in between).
    throw new ApiError(res.status, "That address answered, but not like a Tallied server.");
  }
  return body as T;
}

export const get = <T>(path: string, params?: Params) => api<T>("GET", path, { params });
export const post = <T>(path: string, json?: unknown) => api<T>("POST", path, { json });
export const patch = <T>(path: string, json?: unknown) => api<T>("PATCH", path, { json });
export const put = <T>(path: string, json?: unknown) => api<T>("PUT", path, { json });
export const del = <T>(path: string) => api<T>("DELETE", path);
