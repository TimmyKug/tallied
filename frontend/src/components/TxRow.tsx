import { Clock, Lock } from "lucide-react";
import { useMemo } from "react";
import { counterparty, cx, signedAmount } from "@/lib/format";
import { categoryIndex, useCategories } from "@/lib/queries";
import type { Split } from "@/lib/types";
import { CategoryDot, Initials, Money } from "./ui";

/** One transaction in a list. */
export function TxRow({
  s,
  onClick,
  selected,
  showAccount = true,
  checkbox,
}: {
  s: Split;
  onClick?: () => void;
  selected?: boolean;
  showAccount?: boolean;
  checkbox?: React.ReactNode;
}) {
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const top = s.category ? idx.top(idx.byId.get(s.category.id)) : undefined;
  const amount = signedAmount(s);
  const name = counterparty(s);
  const ownAccount = s.type === "deposit" ? s.destination.name : s.source.name;
  return (
    <div
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onClick?.()}
      className={cx(
        "group flex cursor-pointer items-center gap-3 px-4 py-2.5 transition sm:px-5",
        selected ? "bg-accent-soft" : "hover:bg-surface-2",
      )}
    >
      {checkbox}
      {s.type === "transfer" ? (
        <CategoryDot icon="transfer" color="#94a3b8" />
      ) : s.category ? (
        <CategoryDot icon={s.category.icon ?? top?.icon} color={s.category.color ?? top?.color} />
      ) : (
        <Initials name={name} />
      )}
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5">
          <span className="truncate text-sm font-medium">{name}</span>
          {s.pending && <Clock className="size-3.5 shrink-0 text-warn" aria-label="Pending" />}
          {s.provenance?.category_id?.locked && <Lock className="size-3 shrink-0 text-faint" aria-label="Edited by you" />}
        </div>
        <div className="flex items-center gap-1.5 truncate text-xs text-muted">
          {s.category ? (
            <span>{s.category.name}</span>
          ) : s.type !== "transfer" ? (
            <span className="text-warn">Uncategorised</span>
          ) : null}
          {s.description && s.description !== name && (
            <>
              {(s.category || s.type !== "transfer") && <span className="text-faint">·</span>}
              <span className="truncate">{s.description}</span>
            </>
          )}
        </div>
      </div>
      <div className="shrink-0 text-right">
        <Money
          value={amount}
          currency={s.currency}
          signed={s.type !== "transfer"}
          className={cx("text-sm font-semibold", amount > 0 && s.type !== "transfer" && "text-pos", s.type === "transfer" && "text-muted")}
        />
        {showAccount && <div className="max-w-[9rem] truncate text-[11px] text-faint">{ownAccount}</div>}
        {s.tags.length > 0 && (
          <div className="mt-0.5 flex justify-end gap-1">
            {s.tags.slice(0, 2).map((t) => (
              <span key={t.id} className="rounded bg-surface-3 px-1 text-[10px] text-muted">
                #{t.name}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
