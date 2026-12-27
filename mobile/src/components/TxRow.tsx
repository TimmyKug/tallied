import { Check, Clock, Lock, Split as SplitIcon } from "lucide-react-native";
import { memo, useMemo } from "react";
import { Pressable, View } from "react-native";
import { convertedText, counterparty, money, signedAmount, toNum, transferSide } from "@/lib/format";
import { categoryIndex, useCategories } from "@/lib/queries";
import { ownAccount, partText, startsGroup } from "@/lib/splits";
import { useTheme } from "@/lib/theme";
import type { Split } from "@/lib/types";
import { OriginMarks } from "./Origins";
import { CategoryDot, Initials, Money, T } from "./ui";

function Converted({ text }: { text: string | null }) {
  return text ? (
    <T v="caption" num tone="muted">
      {text}
    </T>
  ) : null;
}

/** One transaction in a list, or one part of a split below the transaction it belongs to
 *  (shown above the first part; `previous` is the row before this one). In the list of one
 *  account, `account` gives a transfer that stands for both accounts its direction. */
export const TxRow = memo(function TxRow({
  s,
  previous,
  onPress,
  onLongPress,
  selected,
  selecting,
  showAccount = true,
  account,
}: {
  s: Split;
  previous?: Split;
  onPress?: () => void;
  onLongPress?: () => void;
  selected?: boolean;
  selecting?: boolean;
  showAccount?: boolean;
  account?: number;
}) {
  const { c } = useTheme();
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const top = s.category ? idx.top(idx.byId.get(s.category.id)) : undefined;
  const amount = signedAmount(s, account);
  const side = transferSide(s, account);
  const isPart = s.group_parts > 1;
  const text = partText(s);
  const name = isPart ? text || s.category?.name || "Part" : counterparty(s);
  const transfer = s.type === "transfer";
  const row = (
    <Pressable
      onPress={onPress}
      onLongPress={onLongPress}
      delayLongPress={300}
      android_ripple={{ color: c.surface3 }}
      style={({ pressed }) => [
        { flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16, paddingVertical: isPart ? 7 : 11 },
        isPart && { marginLeft: 34, borderLeftWidth: 1, borderLeftColor: c.border },
        selected && { backgroundColor: c.accentSoft },
        pressed && !selected && { backgroundColor: c.surface2 },
      ]}
    >
      {selecting ? (
        <View style={{ width: 38, height: 38, alignItems: "center", justifyContent: "center" }}>
          <View style={{ width: 24, height: 24, borderRadius: 12, borderWidth: 2, borderColor: selected ? c.accent : c.border, backgroundColor: selected ? c.accent : "transparent", alignItems: "center", justifyContent: "center" }}>
            {selected && <Check size={14} color={c.accentInk} strokeWidth={3} />}
          </View>
        </View>
      ) : transfer ? (
        <CategoryDot icon="transfer" color="#94a3b8" />
      ) : s.category ? (
        <CategoryDot size={isPart ? "sm" : undefined} icon={s.category.icon ?? top?.icon} color={s.category.color ?? top?.color} />
      ) : (
        <Initials name={name} />
      )}
      <View style={{ flex: 1, minWidth: 0 }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 5 }}>
          <T weight="medium" numberOfLines={transfer ? 2 : 1} style={{ flexShrink: 1 }}>
            {name}
          </T>
          {s.pending && <Clock size={13} color={c.warn} accessibilityLabel="Pending" />}
          {s.provenance?.category_id?.locked && <Lock size={11} color={c.faint} accessibilityLabel="Edited by you" />}
          {!isPart && <OriginMarks origins={s.origins} />}
        </View>
        <T v="small" tone="muted" numberOfLines={1}>
          {s.refund_of ? (
            `Refund for ${s.refund_of.payee}`
          ) : s.category ? (
            s.category.name
          ) : !transfer ? (
            <T v="small" tone="warn">
              Uncategorised
            </T>
          ) : null}
          {!isPart && s.description && s.description !== name ? `${s.category || !transfer ? " · " : ""}${s.description}` : ""}
        </T>
      </View>
      <View style={{ alignItems: "flex-end", maxWidth: "42%" }}>
        <Money value={amount} currency={s.currency} signed={!transfer || side !== 0} weight="semibold" tone={transfer ? (side > 0 ? "posDim" : side < 0 ? "negDim" : "muted") : amount > 0 ? "pos" : amount < 0 ? "neg" : "text"} />
        <Converted text={convertedText(s, account)} />
        {toNum(s.refunded) > 0 && (
          <T v="caption" tone="pos">
            {money(s.refunded, s.currency)} refunded
          </T>
        )}
        {showAccount && !isPart && (!transfer || s.side) && (
          <T v="caption" tone="faint" numberOfLines={1}>
            {ownAccount(s)}
          </T>
        )}
        {s.tags.length > 0 && (
          <View style={{ flexDirection: "row", gap: 4, marginTop: 2 }}>
            {s.tags.slice(0, 2).map((t) => (
              <View key={t.id} style={{ backgroundColor: c.surface3, borderRadius: 5, paddingHorizontal: 4 }}>
                <T v="caption" tone="muted" style={{ fontSize: 10 }}>
                  #{t.name}
                </T>
              </View>
            ))}
          </View>
        )}
      </View>
    </Pressable>
  );
  if (!startsGroup(s, previous)) return row;
  const total = signedAmount({ ...s, amount: s.group_total });
  return (
    <View>
      <Pressable
        onPress={onPress}
        android_ripple={{ color: c.surface3 }}
        style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16, paddingVertical: 11 }}
      >
        <Initials name={counterparty(s)} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 5 }}>
            <T weight="medium" numberOfLines={1} style={{ flexShrink: 1 }}>
              {counterparty(s)}
            </T>
            <OriginMarks origins={s.origins} />
          </View>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 4 }}>
            <SplitIcon size={12} color={c.muted} />
            <T v="small" tone="muted" numberOfLines={1} style={{ flexShrink: 1 }}>
              Split into {s.group_parts}
              {s.group_title ? ` · ${s.group_title}` : ""}
            </T>
          </View>
        </View>
        <View style={{ alignItems: "flex-end", maxWidth: "42%" }}>
          <Money value={total} currency={s.currency} signed weight="semibold" tone={total > 0 ? "pos" : total < 0 ? "neg" : "text"} />
          <Converted text={convertedText(s, account, true)} />
          {showAccount && (
            <T v="caption" tone="faint" numberOfLines={1}>
              {ownAccount(s)}
            </T>
          )}
        </View>
      </Pressable>
      {row}
    </View>
  );
});
