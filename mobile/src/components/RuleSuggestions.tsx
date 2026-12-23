import { router } from "expo-router";
import { ArrowLeftRight } from "lucide-react-native";
import { View, type ViewStyle } from "react-native";
import { useToast } from "@/components/toast";
import { Button, T } from "@/components/ui";
import { money } from "@/lib/format";
import { useDismissSuggestion, useRuleSuggestions } from "@/lib/queries";
import { useTheme } from "@/lib/theme";

/** Rules Tallied offers to add, e.g. for the bank's debits to a connected PayPal account. */
export function RuleSuggestions({ style }: { style?: ViewStyle }) {
  const { c } = useTheme();
  const { data } = useRuleSuggestions();
  const dismiss = useDismissSuggestion();
  const toast = useToast();
  if (!data?.length) return null;
  return (
    <View style={[{ gap: 12 }, style]}>
      {data.map((s) => (
        <View key={s.account_id} style={{ gap: 10, borderRadius: 18, borderWidth: 1, borderColor: c.accent + "4d", backgroundColor: c.accentSoft, paddingHorizontal: 16, paddingVertical: 13 }}>
          <View style={{ flexDirection: "row", gap: 12 }}>
            <ArrowLeftRight size={20} color={c.accent} />
            <T v="small" style={{ flex: 1 }}>
              <T v="small" weight="semibold">
                {s.count} payments to {s.payee}
              </T>{" "}
              ({money(s.total, s.currency)}) count as spending, but {s.payee} is your account “{s.account_name}”. If your purchases there are in Tallied too, they count twice. Make these payments transfers?
            </T>
          </View>
          <View style={{ flexDirection: "row", justifyContent: "flex-end", gap: 8 }}>
            <Button
              title="No thanks"
              size="sm"
              variant="ghost"
              loading={dismiss.isPending && dismiss.variables === s.account_id}
              onPress={() => dismiss.mutate(s.account_id, { onError: (e) => toast((e as Error).message, { tone: "neg" }) })}
            />
            <Button title="Review rule" size="sm" variant="primary" onPress={() => router.push({ pathname: "/rules/edit", params: { suggestion: String(s.account_id) } })} />
          </View>
        </View>
      ))}
    </View>
  );
}
