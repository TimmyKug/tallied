import { Check, Clock, Lock } from "lucide-react-native";
import { memo, useMemo } from "react";
import { Pressable, View } from "react-native";
import { counterparty, signedAmount } from "@/lib/format";
import { categoryIndex, useCategories } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import type { Split } from "@/lib/types";
import { CategoryDot, Initials, Money, T } from "./ui";

/** One transaction in a list. */
export const TxRow = memo(function TxRow({
  s,
  onPress,
  onLongPress,
  selected,
  selecting,
  showAccount = true,
}: {
  s: Split;
  onPress?: () => void;
  onLongPress?: () => void;
  selected?: boolean;
  selecting?: boolean;
  showAccount?: boolean;
}) {
  const { c } = useTheme();
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const top = s.category ? idx.top(idx.byId.get(s.category.id)) : undefined;
  const amount = signedAmount(s);
  const name = counterparty(s);
  const own = s.type === "deposit" ? s.destination.name : s.source.name;
  const transfer = s.type === "transfer";
  return (
    <Pressable
      onPress={onPress}
      onLongPress={onLongPress}
      delayLongPress={300}
      android_ripple={{ color: c.surface3 }}
      style={({ pressed }) => [
        { flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16, paddingVertical: 11 },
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
        <CategoryDot icon={s.category.icon ?? top?.icon} color={s.category.color ?? top?.color} />
      ) : (
        <Initials name={name} />
      )}
      <View style={{ flex: 1, minWidth: 0 }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 5 }}>
          <T weight="medium" numberOfLines={1} style={{ flexShrink: 1 }}>
            {name}
          </T>
          {s.pending && <Clock size={13} color={c.warn} accessibilityLabel="Pending" />}
          {s.provenance?.category_id?.locked && <Lock size={11} color={c.faint} accessibilityLabel="Edited by you" />}
        </View>
        <T v="small" tone="muted" numberOfLines={1}>
          {s.category ? (
            s.category.name
          ) : !transfer ? (
            <T v="small" tone="warn">
              Uncategorised
            </T>
          ) : null}
          {s.description && s.description !== name ? `${s.category || !transfer ? " · " : ""}${s.description}` : ""}
        </T>
      </View>
      <View style={{ alignItems: "flex-end", maxWidth: "42%" }}>
        <Money value={amount} currency={s.currency} signed={!transfer} weight="semibold" tone={transfer ? "muted" : amount > 0 ? "pos" : "text"} />
        {showAccount && (
          <T v="caption" tone="faint" numberOfLines={1}>
            {own}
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
});
