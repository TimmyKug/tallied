import { Tabs } from "expo-router/js-tabs";
import { ArrowDownUp, ChartNoAxesCombined, LayoutDashboard, Menu, PiggyBank } from "lucide-react-native";
import { Platform } from "react-native";
import { NavBar } from "@/components/NavBar";
import { useTheme } from "@/lib/theme";

export default function TabsLayout() {
  const { c } = useTheme();
  return (
    <Tabs
      tabBar={(props) => <NavBar {...props} />}
      screenOptions={{
        headerShown: false,
        sceneStyle: { backgroundColor: c.bg },
        animation: Platform.OS === "web" ? "none" : "fade",
      }}
    >
      <Tabs.Screen name="index" options={{ title: "Overview", tabBarIcon: ({ color, size }) => <LayoutDashboard color={color} size={size} /> }} />
      <Tabs.Screen name="transactions" options={{ title: "Transactions", tabBarIcon: ({ color, size }) => <ArrowDownUp color={color} size={size} /> }} />
      <Tabs.Screen name="budgets" options={{ title: "Budgets", tabBarIcon: ({ color, size }) => <PiggyBank color={color} size={size} /> }} />
      <Tabs.Screen name="reports" options={{ title: "Reports", tabBarIcon: ({ color, size }) => <ChartNoAxesCombined color={color} size={size} /> }} />
      <Tabs.Screen name="more" options={{ title: "More", tabBarIcon: ({ color, size }) => <Menu color={color} size={size} /> }} />
    </Tabs>
  );
}

// A screen that throws shows a recovery screen instead of crashing the app.
export { Crash as ErrorBoundary } from "@/components/Crash";
