import { router } from "expo-router";
import { Bell, Search } from "lucide-react-native";
import { Pressable, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useEvents, useMe } from "@/lib/queries";
import { alpha, type as typeScale, useTheme } from "@/lib/theme";
import { IconButton, Initials } from "./ui";

/** Header of the Overview: a Material 3 search bar with notifications and the profile. */
export function TopBar() {
  const { c } = useTheme();
  const insets = useSafeAreaInsets();
  const { data: events } = useEvents();
  const { data: me } = useMe();
  const unread = events?.filter((e) => !e.read_at).length ?? 0;
  return (
    <View style={{ paddingTop: insets.top + 8, paddingBottom: 8, paddingHorizontal: 16, backgroundColor: c.bg }}>
      <Pressable
        accessibilityRole="search"
        accessibilityLabel="Search transactions"
        onPress={() => router.push("/search")}
        android_ripple={{ color: alpha(c.text, 0.12), foreground: true }}
        style={{ flexDirection: "row", alignItems: "center", height: 56, borderRadius: 28, backgroundColor: c.surfaceContainerHigh, paddingLeft: 16, paddingRight: 4, gap: 12, overflow: "hidden" }}
      >
        <Search size={24} color={c.text} />
        <Text style={[typeScale.bodyLarge, { flex: 1, color: c.muted }]} numberOfLines={1}>
          Search transactions
        </Text>
        <IconButton icon={Bell} label={unread ? `Notifications (${unread} unread)` : "Notifications"} badge={unread > 0} onPress={() => router.push("/notifications")} />
        <Pressable accessibilityRole="button" accessibilityLabel="Profile" onPress={() => router.push("/settings/profile")} hitSlop={4} style={{ paddingRight: 4 }}>
          <Initials name={me?.name || me?.username || "?"} size={32} />
        </Pressable>
      </Pressable>
    </View>
  );
}
