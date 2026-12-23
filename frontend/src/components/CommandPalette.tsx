// ⌘K: jump anywhere, or search transactions with the query language.

import { ArrowRight, CornerDownLeft, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { cx } from "@/lib/format";
import { DEMO } from "@/lib/demo";
import { useAccounts } from "@/lib/queries";

const ALL_PAGES = [
  ["Overview", "/"],
  ["Transactions", "/transactions"],
  ["Uncategorised transactions", "/transactions?q=is:uncategorized"],
  ["Accounts", "/accounts"],
  ["Budgets", "/budgets"],
  ["Subscriptions", "/subscriptions"],
  ["Reports", "/reports"],
  ["Rules", "/rules"],
  ["Import a statement", "/import"],
  ["Bank connections", "/settings/banks"],
  ["Notifications", "/settings/notifications"],
  ["API tokens", "/settings/tokens"],
  ["Settings", "/settings"],
] as const;
const PAGES = DEMO ? ALL_PAGES.filter(([, to]) => to !== "/import" && !to.startsWith("/settings/")) : ALL_PAGES;

const HINTS = ["payee:rewe", "amount>50", "after:2026-01-01", "category:groceries", "is:uncategorized", "tag:holiday"];

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [i, setI] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const { data: accounts } = useAccounts();

  useEffect(() => {
    if (open) {
      setQ("");
      setI(0);
      setTimeout(() => input.current?.focus(), 10);
    }
  }, [open]);

  const items = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const pages = PAGES.filter(([l]) => !needle || l.toLowerCase().includes(needle)).map(([label, to]) => ({ label, to, kind: "Go to" }));
    const accts = (accounts ?? [])
      .filter((a) => ["asset", "liability", "cash"].includes(a.type) && needle && a.name.toLowerCase().includes(needle))
      .map((a) => ({ label: a.name, to: `/accounts/${a.id}`, kind: "Account" }));
    const search = needle ? [{ label: `Search transactions for “${q.trim()}”`, to: `/transactions?q=${encodeURIComponent(q.trim())}`, kind: "Search" }] : [];
    return [...search, ...accts, ...pages].slice(0, 9);
  }, [q, accounts]);

  const go = (to: string) => {
    onClose();
    navigate(to);
  };

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[70] flex items-start justify-center bg-black/45 px-4 pt-[12vh] backdrop-blur-sm" onClick={onClose}>
      <div className="animate-in w-full max-w-xl overflow-hidden rounded-3xl border border-line bg-surface shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 border-b border-line px-5">
          <Search className="size-5 text-muted" />
          <input
            ref={input}
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setI(0);
            }}
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              if (e.key === "ArrowDown") setI((x) => Math.min(x + 1, items.length - 1));
              if (e.key === "ArrowUp") setI((x) => Math.max(x - 1, 0));
              if (e.key === "Enter" && items[i]) go(items[i].to);
            }}
            placeholder="Search or jump to…"
            className="h-14 flex-1 bg-transparent text-base outline-none placeholder:text-faint"
          />
        </div>
        <ul className="max-h-[50vh] overflow-y-auto p-2">
          {items.map((it, idx) => (
            <li key={it.to + it.label}>
              <button
                onMouseEnter={() => setI(idx)}
                onClick={() => go(it.to)}
                className={cx("flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm", idx === i ? "bg-surface-2" : "")}
              >
                <span className="w-16 shrink-0 text-xs text-faint">{it.kind}</span>
                <span className="flex-1 truncate">{it.label}</span>
                {idx === i ? <CornerDownLeft className="size-4 text-faint" /> : <ArrowRight className="size-4 text-transparent" />}
              </button>
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap gap-1.5 border-t border-line px-5 py-3 text-xs text-faint">
          Try
          {HINTS.map((h) => (
            <button key={h} className="rounded-md bg-surface-2 px-1.5 font-mono text-muted hover:text-ink" onClick={() => setQ(h)}>
              {h}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
