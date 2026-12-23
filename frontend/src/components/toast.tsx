import { CheckCircle2, CircleAlert } from "lucide-react";
import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { cx } from "@/lib/format";

type Toast = { id: number; text: string; tone: "ok" | "error"; action?: { label: string; run: () => void } };
const Ctx = createContext<(t: Omit<Toast, "id">) => void>(() => {});

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    // The same message again replaces the one still showing.
    setToasts((ts) => [...ts.filter((x) => x.text !== t.text).slice(-2), { ...t, id }]);
    setTimeout(() => setToasts((ts) => ts.filter((x) => x.id !== id)), t.action ? 7000 : 3500);
  }, []);
  useEffect(() => {
    const onReadonly = (e: Event) => push({ text: (e as CustomEvent<string>).detail, tone: "error" });
    window.addEventListener("tallied:demo-readonly", onReadonly);
    return () => window.removeEventListener("tallied:demo-readonly", onReadonly);
  }, [push]);
  return (
    <Ctx.Provider value={push}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 bottom-20 z-[60] flex flex-col items-center gap-2 px-4 sm:bottom-6">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className={cx(
              "animate-in pointer-events-auto flex items-center gap-3 rounded-2xl border border-line bg-surface px-4 py-3 text-sm shadow-2xl",
            )}
          >
            {t.tone === "ok" ? <CheckCircle2 className="size-4 text-accent" /> : <CircleAlert className="size-4 text-neg" />}
            <span>{t.text}</span>
            {t.action && (
              <button className="font-semibold text-accent hover:underline" onClick={t.action.run}>
                {t.action.label}
              </button>
            )}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useToast() {
  const push = useContext(Ctx);
  return {
    ok: (text: string, action?: Toast["action"]) => push({ text, tone: "ok", action }),
    error: (e: unknown) => push({ text: e instanceof Error ? e.message : String(e), tone: "error" }),
  };
}
