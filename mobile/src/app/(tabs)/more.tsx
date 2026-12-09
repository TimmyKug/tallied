import { type Href, router } from "expo-router";
import { ArrowLeftRight, Bell, Building2, CalendarClock, FileUp, KeyRound, PiggyBank, Search, Settings, Shapes, Wallet, Wand2 } from "lucide-react-native";
import { View } from "react-native";
import { Card, Initials, List, Row, Screen, SectionLabel, T } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useEvents, useMe, useSubscriptions } from "@/lib/queries";
import { useTheme } from "@/lib/theme";

export default function More() {
  const { c } = useTheme();
  const { data: me } = useMe();
  const { server } = useAuth();
  const { data: events } = useEvents();
  const { data: subs } = useSubscriptions();
  const unread = events?.filter((e) => !e.read_at).length ?? 0;
  const detected = subs?.filter((s) => s.status === "detected").length ?? 0;
  const go = (to: string) => () => router.push(to as Href);
  const count = (n: number) =>
    n ? (
      <View style={{ minWidth: 22, height: 22, borderRadius: 11, paddingHorizontal: 6, backgroundColor: c.accent, alignItems: "center", justifyContent: "center" }}>
        <T v="caption" style={{ color: c.accentInk, fontWeight: "600" }}>
          {n}
        </T>
      </View>
    ) : undefined;
  return (
    <Screen title="More">
      <Card onPress={go("/settings/profile")}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 14, padding: 16 }}>
          <Initials name={me?.name || me?.username || "?"} size={46} />
          <View style={{ flex: 1, minWidth: 0 }}>
            <T v="title">{me?.name || me?.username || "…"}</T>
            <T v="small" tone="muted" numberOfLines={1}>
              {server.replace(/^https?:\/\//, "")}
            </T>
          </View>
        </View>
      </Card>

      <SectionLabel>Money</SectionLabel>
      <List>
        <Row icon={Wallet} title="Accounts" chevron onPress={go("/accounts")} />
        <Row icon={CalendarClock} title="Subscriptions & contracts" trailing={count(detected)} chevron onPress={go("/subscriptions")} />
        <Row icon={PiggyBank} title="Savings goals" chevron onPress={go("/budgets?tab=goals")} />
        <Row icon={ArrowLeftRight} title="Uncategorised transactions" chevron onPress={go("/transactions?q=is:uncategorized")} />
      </List>

      <SectionLabel>Automation</SectionLabel>
      <List>
        <Row icon={Wand2} title="Rules" chevron onPress={go("/rules")} />
        <Row icon={FileUp} title="Import a statement" chevron onPress={go("/import")} />
        <Row icon={Building2} title="Bank connections" chevron onPress={go("/settings/banks")} />
        <Row icon={Shapes} title="Categories & tags" chevron onPress={go("/settings/categories")} />
      </List>

      <SectionLabel>App</SectionLabel>
      <List>
        <Row icon={Bell} title="Notifications" trailing={count(unread)} chevron onPress={go("/notifications")} />
        <Row icon={Search} title="Search" chevron onPress={go("/search")} />
        <Row icon={KeyRound} title="API & assistants" chevron onPress={go("/settings/tokens")} />
        <Row icon={Settings} title="Settings" chevron onPress={go("/settings")} />
      </List>
    </Screen>
  );
}
