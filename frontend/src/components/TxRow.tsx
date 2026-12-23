import { Clock, Lock, Split as SplitIcon } from "lucide-react";
import { useMemo } from "react";
import { counterparty, cx, money, signedAmount, toNum } from "@/lib/format";
import { categoryIndex, useCategories } from "@/lib/queries";
import { partText, startsGroup } from "@/lib/splits";
import type { Split } from "@/lib/types";
import { CategoryDot, Initials, Money } from "./ui";

/** One transaction in a list, or one part of a split below the transaction it belongs to
 *  (shown above the first part; `previous` is the row before this one). */
export function TxRow({
  s,
  previous,
  onClick,
  selected,
  showAccount = true,
  checkbox,
}: {
  s: Split;
  previous?: Split;
  onClick?: () => void;
  selected?: boolean;
  showAccount?: boolean;
  checkbox?: React.ReactNode;
}) {
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const top = s.category ? idx.top(idx.byId.get(s.category.id)) : undefined;
  const amount = signedAmount(s);
  const isPart = s.group_parts > 1;
  const text = partText(s);
  const name = isPart ? text || s.category?.name || "Part" : counterparty(s);
  const ownAccount = s.type === "deposit" ? s.destination.name : s.source.name;
  const row = (
    <div
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onClick?.()}
      className={cx(
        "group flex cursor-pointer items-center gap-3 px-4 transition sm:px-5",
        isPart ? "ml-8 border-l border-line py-1.5" : "py-2.5",
        selected ? "bg-accent-soft" : "hover:bg-surface-2",
      )}
    >
      {checkbox}
      {s.type === "transfer" ? (
        <CategoryDot icon="transfer" color="#94a3b8" />
      ) : s.category ? (
        <CategoryDot size={isPart ? "sm" : undefined} icon={s.category.icon ?? top?.icon} color={s.category.color ?? top?.color} />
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
          {s.refund_of ? (
            <span>Refund for {s.refund_of.payee}</span>
          ) : s.category ? (
            <span>{s.category.name}</span>
          ) : s.type !== "transfer" ? (
            <span className="text-warn">Uncategorised</span>
          ) : null}
          {!isPart && s.description && s.description !== name && (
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
        {toNum(s.refunded) > 0 && <div className="text-[11px] text-pos">{money(s.refunded, s.currency)} refunded</div>}
        {showAccount && !isPart && <div className="max-w-[9rem] truncate text-[11px] text-faint">{ownAccount}</div>}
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
  if (!startsGroup(s, previous)) return row;
  const total = signedAmount({ ...s, amount: s.group_total });
  return (
    <div>
      <div
        role="button"
        tabIndex={0}
        onClick={onClick}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onClick?.()}
        className="flex cursor-pointer items-center gap-3 px-4 py-2.5 transition hover:bg-surface-2 sm:px-5"
      >
        {checkbox && <span className="hidden size-4 shrink-0 sm:block" />}
        <Initials name={counterparty(s)} />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{counterparty(s)}</div>
          <div className="flex items-center gap-1 truncate text-xs text-muted">
            <SplitIcon className="size-3 shrink-0" /> Split into {s.group_parts}
            {s.group_title && <span className="truncate"> · {s.group_title}</span>}
          </div>
        </div>
        <div className="shrink-0 text-right">
          <Money value={total} currency={s.currency} signed className={cx("text-sm font-semibold", total > 0 && "text-pos")} />
          {showAccount && <div className="max-w-[9rem] truncate text-[11px] text-faint">{ownAccount}</div>}
        </div>
      </div>
      {row}
    </div>
  );
}
