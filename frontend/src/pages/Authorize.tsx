import { useMutation, useQuery } from "@tanstack/react-query";
import { ShieldCheck, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { Navigate, useLocation } from "react-router";
import { LogoMark } from "@/components/Logo";
import { Button, ErrorNote, Spinner } from "@/components/ui";
import { get, post } from "@/lib/api";
import { useMe } from "@/lib/queries";

type Info = { client_name: string; client_host: string; redirect_host: string; local: boolean; scopes: Record<string, string> };

// An assistant sends the user here to be let in (login for the MCP server, docs/mcp.md).
export default function Authorize() {
  const { pathname, search } = useLocation();
  const params = Object.fromEntries(new URLSearchParams(search));
  const me = useMe();
  const info = useQuery({
    queryKey: ["oauth-authorize", search],
    queryFn: () => get<Info>("/oauth/authorize", params),
    enabled: me.isSuccess,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const [scopes, setScopes] = useState<string[]>(["read"]);
  const decide = useMutation({
    mutationFn: (decision: "allow" | "deny") => post<{ redirect: string }>("/oauth/authorize", { ...params, decision, scopes }),
    onSuccess: (r) => window.location.assign(r.redirect),
  });
  if (me.isError) return <Navigate to={`/login?next=${encodeURIComponent(pathname + search)}`} replace />;
  const a = info.data;
  const leaving = decide.isPending || decide.isSuccess;
  return (
    <div className="flex min-h-dvh items-center justify-center px-4 py-8">
      <main className="animate-in w-full max-w-md">
        <div className="mb-6 flex flex-col items-center text-center">
          <LogoMark className="mb-4 size-12" />
          <h1 className="font-display text-4xl leading-tight">{a ? "Connect an assistant?" : info.isError ? "Can't connect" : "One moment"}</h1>
        </div>
        <div className="space-y-4 rounded-3xl border border-line bg-surface p-6 shadow-card">
          {(me.isPending || (me.isSuccess && info.isPending)) && <div className="flex justify-center"><Spinner /></div>}
          {info.isError && (
            <>
              <ErrorNote error={info.error} />
              <p className="text-sm text-muted">Nothing was shared. Go back to the assistant and try again.</p>
            </>
          )}
          {a && (
            <>
              <p className="text-sm">
                An assistant that calls itself <b className="break-words">{a.client_name}</b> wants to use Tallied as <b>{me.data?.username}</b>.
              </p>
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 rounded-xl bg-surface-2 p-3 text-sm">
                <dt className="text-muted">Comes from</dt>
                <dd className="font-mono text-[13px] break-all">{a.client_host}</dd>
                <dt className="text-muted">Returns to</dt>
                <dd className="font-mono text-[13px] break-all">{a.local ? "a program on this computer" : a.redirect_host}</dd>
              </dl>
              {a.local && (
                <p className="flex gap-2 rounded-xl bg-warn/10 p-3 text-sm">
                  <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn" />
                  Any program on this computer could be asking. Continue only if you just started this yourself.
                </p>
              )}
              <fieldset className="space-y-2">
                <legend className="mb-2 text-sm font-medium">It may</legend>
                {Object.entries(a.scopes).map(([k, label]) => (
                  <label key={k} className="flex items-start gap-3 rounded-xl border border-line p-3 text-sm">
                    <input
                      type="checkbox"
                      className="mt-0.5 accent-[var(--accent)]"
                      checked={scopes.includes(k)}
                      disabled={k === "read"}
                      onChange={(e) => setScopes(e.target.checked ? [...scopes, k] : scopes.filter((s) => s !== k))}
                    />
                    <span>{label}</span>
                  </label>
                ))}
              </fieldset>
              <p className="flex gap-2 text-xs text-muted">
                <ShieldCheck className="size-4 shrink-0" />
                What it reads goes to the assistant's provider. It can't move money, see bank logins or change amounts. Disconnect it any time under Settings → API & assistants.
              </p>
              <ErrorNote error={decide.error} />
              <div className="grid grid-cols-2 gap-3">
                <Button disabled={leaving} onClick={() => decide.mutate("deny")}>Cancel</Button>
                <Button variant="primary" loading={leaving} onClick={() => decide.mutate("allow")}>Allow</Button>
              </div>
            </>
          )}
        </div>
      </main>
    </div>
  );
}
