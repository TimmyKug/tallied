import { Check, Sparkles, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { cx } from "@/lib/format";
import { categoryIndex, useCategories } from "@/lib/queries";
import type { Category } from "@/lib/types";
import { CategoryDot } from "./ui";

/** Searchable category list. Typing a new "Parent / Child" name offers to create it. */
export function CategoryPicker({
  value,
  onPick,
  autoFocus,
}: {
  value: number | null;
  onPick: (c: { id?: number; name?: string } | null) => void;
  autoFocus?: boolean;
}) {
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const [q, setQ] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (autoFocus) input.current?.focus();
  }, [autoFocus]);
  const needle = q.trim().toLowerCase();
  const list = idx.sorted.filter((c) => !needle || idx.fullName(c).toLowerCase().includes(needle));
  const exact = list.some((c) => idx.fullName(c).toLowerCase() === needle || c.name.toLowerCase() === needle);
  const top = (c: Category) => idx.top(c) ?? c;
  return (
    <div>
      <input
        ref={input}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            if (list[0]) onPick({ id: list[0].id });
            else if (needle) onPick({ name: q.trim() });
          }
        }}
        placeholder="Find a category…"
        className="mb-2 h-10 w-full rounded-xl border border-line bg-surface-2 px-3 text-sm outline-none focus:border-accent"
      />
      <ul className="max-h-72 overflow-y-auto">
        {value !== null && !needle && (
          <li>
            <button onClick={() => onPick(null)} className="flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left text-sm text-muted hover:bg-surface-2">
              <span className="inline-flex size-7 items-center justify-center rounded-lg bg-surface-3">
                <X className="size-3.5" />
              </span>
              No category
            </button>
          </li>
        )}
        {list.map((c) => (
          <li key={c.id}>
            <button
              onClick={() => onPick({ id: c.id })}
              className={cx("flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left text-sm hover:bg-surface-2", c.id === value && "bg-accent-soft")}
            >
              <CategoryDot size="sm" icon={top(c).icon} color={top(c).color} />
              <span className={c.parent_id ? "" : "font-medium"}>
                {c.parent_id ? (
                  <>
                    <span className="text-faint">{idx.byId.get(c.parent_id)?.name} / </span>
                    {c.name}
                  </>
                ) : (
                  c.name
                )}
              </span>
              {c.id === value && <Check className="ml-auto size-4 text-accent" />}
            </button>
          </li>
        ))}
        {needle && !exact && (
          <li>
            <button onClick={() => onPick({ name: q.trim() })} className="flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left text-sm text-accent hover:bg-surface-2">
              <Sparkles className="size-4" /> Create “{q.trim()}”
            </button>
          </li>
        )}
      </ul>
    </div>
  );
}

export function TagEditor({ tags, onChange }: { tags: string[]; onChange: (t: string[]) => void }) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const t = draft.trim().replace(/^#/, "");
    if (t && !tags.includes(t)) onChange([...tags, t]);
    setDraft("");
  };
  return (
    <div className="flex min-h-10 flex-wrap items-center gap-1.5 rounded-xl border border-line bg-surface-2 px-2 py-1.5">
      {tags.map((t) => (
        <span key={t} className="inline-flex items-center gap-1 rounded-lg bg-surface-3 px-2 py-0.5 text-xs">
          #{t}
          <button aria-label={`Remove ${t}`} onClick={() => onChange(tags.filter((x) => x !== t))} className="text-faint hover:text-ink">
            <X className="size-3" />
          </button>
        </span>
      ))}
      <input
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === ",") {
            e.preventDefault();
            add();
          } else if (e.key === "Backspace" && !draft && tags.length) onChange(tags.slice(0, -1));
        }}
        onBlur={add}
        placeholder={tags.length ? "" : "Add tags…"}
        className="min-w-20 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-faint"
      />
    </div>
  );
}
