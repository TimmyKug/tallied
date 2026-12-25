import { router } from "expo-router";
import { type StyleProp, View, type ViewStyle } from "react-native";
import { useCurrencies } from "@/lib/currencies";
import { date } from "@/lib/format";
import { T } from "./ui";

const list = (names: string[]) => names.join(", ").replace(/, ([^,]*)$/, " and $1");

/** Under totals: that other currencies are converted, what couldn't be, and accounts whose
 *  balance mixes currencies. Shows nothing to somebody with one currency. */
export function CurrencyNote({ missing = [], style }: { missing?: string[]; style?: StyleProp<ViewStyle> }) {
  const { data } = useCurrencies();
  const converted = Object.keys(data?.rates ?? {});
  const left = [...new Set([...missing, ...(data?.unconverted ?? [])])].sort();
  const mixed = data?.mismatched_accounts ?? [];
  if (!converted.length && !left.length && !mixed.length) return null;
  return (
    <View style={[{ gap: 4 }, style]}>
      {converted.length > 0 && (
        <T v="caption" tone="faint">
          {list(converted)} converted{data?.as_of ? ` at exchange rates of ${date(data.as_of)}` : ""}.
        </T>
      )}
      {left.length > 0 && (
        <T v="caption" tone="warn">
          Not counted: amounts in {list(left)}, as Tallied has no exchange rate for {left.length === 1 ? "it" : "them"}.
        </T>
      )}
      {mixed.map((a) => (
        <T key={a.id} v="caption" tone="warn" onPress={() => router.push(`/accounts/${a.id}`)}>
          {a.name} is set to {a.currency} but has bookings in {list(a.bookings)}, so its balance is wrong. Edit the account if it isn't in {a.currency}.
        </T>
      ))}
    </View>
  );
}
