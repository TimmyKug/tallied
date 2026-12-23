// Thin fetch wrapper for the Tallied API. Auth is a same-site session cookie.

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public detail?: unknown,
  ) {
    super(message);
  }
}

type Params = Record<string, string | number | boolean | undefined | null | string[]>;

function qs(params?: Params): string {
  if (!params) return "";
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, x));
    else sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

function message(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) {
    // FastAPI validation errors
    return detail
      .map((d: { loc?: string[]; msg?: string }) =>
        [d.loc?.slice(1).join("."), d.msg].filter(Boolean).join(": "),
      )
      .join("; ");
  }
  return `Request failed (${status})`;
}

export async function api<T = unknown>(
  method: string,
  path: string,
  opts: { params?: Params; json?: unknown; form?: FormData } = {},
): Promise<T> {
  // Spelled out rather than DEMO, so other builds leave the demo's code out.
  if (import.meta.env.MODE === "demo") return (await import("@/demo/backend")).answer(method, `${path}${qs(opts.params)}`, opts.json) as Promise<T>;
  // X-Tallied-Client: a custom header no other site can send without our (absent) CORS
  // consent; the server requires it on writes (CSRF protection, see backend api/app.py).
  const init: RequestInit = { method, credentials: "same-origin", headers: { "X-Tallied-Client": "web" } };
  if (opts.json !== undefined) {
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
    init.body = JSON.stringify(opts.json);
  } else if (opts.form) {
    init.body = opts.form;
  }
  const res = await fetch(`/api${path}${qs(opts.params)}`, init);
  if (res.status === 204) return undefined as T;
  const body = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) {
    const detail = body?.detail;
    if (res.status === 401) window.dispatchEvent(new CustomEvent("tallied:unauthorized"));
    throw new ApiError(res.status, message(detail, res.status), detail);
  }
  return body as T;
}

export const get = <T>(path: string, params?: Params) => api<T>("GET", path, { params });
export const post = <T>(path: string, json?: unknown) => api<T>("POST", path, { json });
export const patch = <T>(path: string, json?: unknown) => api<T>("PATCH", path, { json });
export const put = <T>(path: string, json?: unknown) => api<T>("PUT", path, { json });
export const del = <T>(path: string) => api<T>("DELETE", path);
