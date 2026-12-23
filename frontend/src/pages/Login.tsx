import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Lock } from "lucide-react";
import { type FormEvent, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { LogoMark } from "@/components/Logo";
import { Button, ErrorNote, Field, Input } from "@/components/ui";
import { get, post } from "@/lib/api";
import { safeNext } from "@/lib/next";

export default function Login() {
  const status = useQuery({
    queryKey: ["auth-status"],
    queryFn: () => get<{ has_users: boolean; signup_open: boolean }>("/auth/status"),
  });
  const signup = status.data?.signup_open ?? false;
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();
  const next = safeNext(useSearchParams()[0].get("next"));
  const qc = useQueryClient();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await post(signup ? "/auth/signup" : "/auth/login", signup ? { username, password, name } : { username, password });
      await qc.invalidateQueries();
      navigate(next ?? (signup ? "/import" : "/"), { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative flex min-h-dvh items-center justify-center overflow-hidden px-4">
      {/* Soft tally-mark backdrop */}
      <div className="pointer-events-none absolute inset-0 opacity-[0.07]" aria-hidden>
        <svg className="h-full w-full" preserveAspectRatio="xMidYMid slice" viewBox="0 0 800 600">
          {Array.from({ length: 9 }).map((_, row) =>
            Array.from({ length: 7 }).map((__, col) => {
              const x = col * 120 + (row % 2) * 60 - 20;
              const y = row * 72 + 10;
              return (
                <g key={`${row}-${col}`} className="stroke-ink" strokeWidth="4" strokeLinecap="round">
                  {[0, 14, 28, 42].map((dx) => (
                    <path key={dx} d={`M${x + dx} ${y}v40`} />
                  ))}
                  <path d={`M${x - 8} ${y + 30}L${x + 50} ${y + 8}`} className="stroke-accent" />
                </g>
              );
            }),
          )}
        </svg>
      </div>

      <div className="animate-in relative w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center text-center">
          <LogoMark className="mb-5 size-14" />
          <h1 className="font-display text-5xl leading-none">{signup ? "Welcome." : "Tallied"}</h1>
          <p className="mt-3 text-sm text-muted">
            {signup ? "Create your account. It stays on this server." : "Your finances, tallied."}
          </p>
        </div>
        <form onSubmit={submit} className="space-y-4 rounded-3xl border border-line bg-surface p-6 shadow-card">
          {signup && (
            <Field label="Your name">
              <Input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" placeholder="Optional" />
            </Field>
          )}
          <Field label="Username">
            <Input required value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" autoCapitalize="none" spellCheck={false} autoFocus />
          </Field>
          <Field label="Password" hint={signup ? "At least 10 characters." : undefined}>
            <Input
              type="password"
              required
              minLength={signup ? 10 : undefined}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={signup ? "new-password" : "current-password"}
            />
          </Field>
          <ErrorNote error={error} />
          <Button variant="primary" className="w-full" loading={busy} type="submit">
            {signup ? "Create account" : "Log in"} <ArrowRight className="size-4" />
          </Button>
        </form>
        <p className="mt-6 flex items-center justify-center gap-1.5 text-xs text-faint">
          <Lock className="size-3" /> Self-hosted. Your data never leaves this server.
        </p>
      </div>
    </div>
  );
}
