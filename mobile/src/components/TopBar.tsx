import { router } from "expo-router";
import { Bell, Search } from "lucide-react-native";
import { View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { useEvents } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import { Logo } from "./Logo";
import { IconButton } from "./ui";

/** Header of the tab screens: logo, search and notifications. */
export function TopBar() {
  const { c } = useTheme();
  const insets = useSafeAreaInsets();
  const { data: events } = useEvents();
  const unread = events?.filter((e) => !e.read_at).length ?? 0;
  return (
    <View style={{ paddingTop: insets.top + 6, paddingBottom: 6, paddingHorizontal: 16, flexDirection: "row", alignItems: "center", backgroundColor: c.bg }}>
      <Logo size={24} />
      <View style={{ flex: 1 }} />
      <IconButton icon={Search} label="Search" onPress={() => router.push("/search")} />
      <IconButton icon={Bell} label={unread ? `Notifications (${unread} unread)` : "Notifications"} badge={unread > 0} onPress={() => router.push("/notifications")} />
    </View>
  );
}
