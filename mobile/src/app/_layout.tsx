import { InstrumentSerif_400Regular } from "@expo-google-fonts/instrument-serif";
import { Inter_400Regular, Inter_500Medium, Inter_600SemiBold, Inter_700Bold } from "@expo-google-fonts/inter";
import { QueryClientProvider } from "@tanstack/react-query";
import { useFonts } from "expo-font";
import { DarkTheme, DefaultTheme, Stack, ThemeProvider as NavThemeProvider } from "expo-router";
import * as SplashScreen from "expo-splash-screen";
import { StatusBar } from "expo-status-bar";
import * as SystemUI from "expo-system-ui";
import { useEffect } from "react";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { ToastProvider } from "@/components/toast";
import { AuthProvider, useAuth } from "@/lib/auth";
import { queryClient } from "@/lib/queries";
import { fonts, ThemeProvider, useTheme } from "@/lib/theme";

SplashScreen.preventAutoHideAsync().catch(() => {});

function Navigator() {
  const { status } = useAuth();
  const { c, dark } = useTheme();
  useEffect(() => {
    SystemUI.setBackgroundColorAsync(c.bg).catch(() => {});
  }, [c.bg]);
  useEffect(() => {
    if (status !== "loading") SplashScreen.hideAsync().catch(() => {});
  }, [status]);
  if (status === "loading") return null;
  const base = dark ? DarkTheme : DefaultTheme;
  const navTheme = {
    ...base,
    colors: { ...base.colors, primary: c.accent, background: c.bg, card: c.bg, text: c.text, border: c.border, notification: c.accent },
  };
  return (
    <NavThemeProvider value={navTheme}>
      <StatusBar style={dark ? "light" : "dark"} />
      <Stack
        screenOptions={{
          headerStyle: { backgroundColor: c.bg },
          headerShadowVisible: false,
          headerTintColor: c.text,
          headerTitleStyle: { fontFamily: fonts.semibold, fontSize: 17 },
          headerBackButtonDisplayMode: "minimal",
          contentStyle: { backgroundColor: c.bg },
          animation: "slide_from_right",
        }}
      >
        <Stack.Protected guard={status === "signedOut"}>
          <Stack.Screen name="sign-in" options={{ headerShown: false, animation: "fade" }} />
        </Stack.Protected>
        <Stack.Protected guard={status === "locked"}>
          <Stack.Screen name="lock" options={{ headerShown: false, animation: "fade" }} />
        </Stack.Protected>
        <Stack.Protected guard={status === "signedIn"}>
          <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
          <Stack.Screen name="tx/[id]" options={{ title: "", presentation: "card" }} />
          <Stack.Screen name="tx/new" options={{ title: "New transaction", presentation: "modal", animation: "slide_from_bottom" }} />
          <Stack.Screen name="search" options={{ title: "Search", animation: "fade" }} />
          <Stack.Screen name="notifications" options={{ title: "Notifications" }} />
          <Stack.Screen name="accounts/index" options={{ title: "" }} />
          <Stack.Screen name="accounts/[id]" options={{ title: "" }} />
          <Stack.Screen name="subscriptions/index" options={{ title: "" }} />
          <Stack.Screen name="subscriptions/[id]" options={{ title: "" }} />
          <Stack.Screen name="payees/[id]" options={{ title: "" }} />
          <Stack.Screen name="rules/index" options={{ title: "" }} />
          <Stack.Screen name="rules/edit" options={{ title: "Rule", presentation: "modal", animation: "slide_from_bottom" }} />
          <Stack.Screen name="import" options={{ title: "" }} />
          <Stack.Screen name="settings/index" options={{ title: "" }} />
          <Stack.Screen name="settings/profile" options={{ title: "" }} />
          <Stack.Screen name="settings/banks" options={{ title: "" }} />
          <Stack.Screen name="settings/categories" options={{ title: "" }} />
          <Stack.Screen name="settings/notifications" options={{ title: "" }} />
          <Stack.Screen name="settings/tokens" options={{ title: "" }} />
          <Stack.Screen name="settings/activity" options={{ title: "" }} />
          <Stack.Screen name="settings/users" options={{ title: "" }} />
          <Stack.Screen name="settings/danger" options={{ title: "" }} />
        </Stack.Protected>
      </Stack>
    </NavThemeProvider>
  );
}

export default function RootLayout() {
  const [loaded] = useFonts({ Inter_400Regular, Inter_500Medium, Inter_600SemiBold, Inter_700Bold, InstrumentSerif_400Regular });
  if (!loaded) return null;
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <ThemeProvider>
          <QueryClientProvider client={queryClient}>
            <AuthProvider>
              <ToastProvider>
                <Navigator />
              </ToastProvider>
            </AuthProvider>
          </QueryClientProvider>
        </ThemeProvider>
      </SafeAreaProvider>
    </GestureHandlerRootView>
  );
}

// A screen that throws shows a recovery screen instead of crashing the app.
export { Crash as ErrorBoundary } from "@/components/Crash";
