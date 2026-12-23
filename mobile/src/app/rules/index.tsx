import { useQuery } from "@tanstack/react-query";
import { router, Stack } from "expo-router";
import { Plus, Wand2 } from "lucide-react-native";
import { View } from "react-native";
import { RuleSuggestions } from "@/components/RuleSuggestions";
import { Badge, Button, Card, Divider, Empty, ErrorState, IconButton, LoadingList, Row, Screen, T } from "@/components/ui";
import { get } from "@/lib/api";
import { useAccounts } from "@/lib/queries";
import { describeRule } from "@/lib/rules";
import { useTheme } from "@/lib/theme";
import type { Rule } from "@/lib/types";

export default function Rules() {
  const { c } = useTheme();
  const rules = useQuery({ queryKey: ["rules"], queryFn: () => get<Rule[]>("/rules") });
  const { data: accounts } = useAccounts();
  const add = () => router.push("/rules/edit");
  return (
    <>
      <Stack.Screen options={{ title: "", headerRight: () => <IconButton icon={Plus} label="New rule" tone="accent" onPress={add} /> }} />
      <Screen title="Rules" subtitle="Teach Tallied once; it handles every matching transaction from then on." onRefresh={() => rules.refetch()}>
        <RuleSuggestions style={{ marginBottom: 14 }} />
        {rules.error && !rules.data ? (
          <ErrorState error={rules.error} onRetry={() => rules.refetch()} />
        ) : rules.isPending ? (
          <LoadingList rows={4} />
        ) : !rules.data?.length ? (
          <Card>
            <Empty icon={Wand2} title="No rules yet" action={<Button title="Create a rule" variant="primary" onPress={add} />}>
              Rules categorise, tag and rename transactions automatically. Tip: open any transaction and choose “Make a rule”.
            </Empty>
          </Card>
        ) : (
          <Card>
            {rules.data.map((r, i) => {
              const { t, a } = describeRule(r, accounts);
              return (
                <View key={r.id} style={!r.active ? { opacity: 0.5 } : undefined}>
                  {i > 0 && <Divider inset={62} />}
                  <Row
                    leading={
                      <View style={{ width: 34, height: 34, borderRadius: 10, backgroundColor: c.accentSoft, alignItems: "center", justifyContent: "center", alignSelf: "flex-start" }}>
                        <Wand2 size={16} color={c.accent} />
                      </View>
                    }
                    title={
                      <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                        <T weight="medium" numberOfLines={1} style={{ flexShrink: 1 }}>
                          {r.name}
                        </T>
                        {r.created_by !== "user" && <Badge>{r.created_by.replace("token:", "")}</Badge>}
                      </View>
                    }
                    subtitle={
                      <T v="small" tone="muted" numberOfLines={3}>
                        <T v="small" tone="faint">
                          When{" "}
                        </T>
                        {t}
                        <T v="small" tone="faint">
                          {" "}→{" "}
                        </T>
                        {a}
                      </T>
                    }
                    trailing={
                      <T v="caption" tone="faint" num>
                        {r.hits} hits
                      </T>
                    }
                    onPress={() => router.push({ pathname: "/rules/edit", params: { id: String(r.id) } })}
                  />
                </View>
              );
            })}
          </Card>
        )}
      </Screen>
    </>
  );
}
