import { Tabs } from "expo-router";
import { ArrowDownUp, ChartNoAxesCombined, LayoutDashboard, Menu, PiggyBank } from "lucide-react-native";
import { Platform } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { haptic } from "@/components/ui";
import { fonts, useTheme } from "@/lib/theme";

export default function TabsLayout() {
  const { c } = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarActiveTintColor: c.accent,
        tabBarInactiveTintColor: c.muted,
        tabBarLabelStyle: { fontFamily: fonts.medium, fontSize: 11 },
        tabBarStyle: {
          backgroundColor: c.surface,
          borderTopColor: c.border,
          height: 64 + insets.bottom,
          paddingTop: 6,
          paddingBottom: insets.bottom + 8,
        },
        sceneStyle: { backgroundColor: c.bg },
        animation: Platform.OS === "web" ? "none" : "shift",
      }}
      screenListeners={{ tabPress: () => haptic() }}
    >
      <Tabs.Screen name="index" options={{ title: "Overview", tabBarIcon: ({ color, size }) => <LayoutDashboard color={color} size={size - 2} /> }} />
      <Tabs.Screen name="transactions" options={{ title: "Transactions", tabBarIcon: ({ color, size }) => <ArrowDownUp color={color} size={size - 2} /> }} />
      <Tabs.Screen name="budgets" options={{ title: "Budgets", tabBarIcon: ({ color, size }) => <PiggyBank color={color} size={size - 2} /> }} />
      <Tabs.Screen name="reports" options={{ title: "Reports", tabBarIcon: ({ color, size }) => <ChartNoAxesCombined color={color} size={size - 2} /> }} />
      <Tabs.Screen name="more" options={{ title: "More", tabBarIcon: ({ color, size }) => <Menu color={color} size={size - 2} /> }} />
    </Tabs>
  );
}

// A screen that throws shows a recovery screen instead of crashing the app.
export { Crash as ErrorBoundary } from "@/components/Crash";
