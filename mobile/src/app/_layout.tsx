import { QueryClientProvider } from "@tanstack/react-query";
import { DarkTheme, DefaultTheme, Stack, ThemeProvider as NavThemeProvider } from "expo-router";
import * as SplashScreen from "expo-splash-screen";
import { StatusBar } from "expo-status-bar";
import * as SystemUI from "expo-system-ui";
import { useEffect } from "react";
import { GestureHandlerRootView } from "react-native-gesture-handler";
import { SafeAreaProvider } from "react-native-safe-area-context";
import { DialogHost } from "@/components/dialog";
import { LockCover } from "@/components/LockScreen";
import { ToastProvider } from "@/components/toast";
import { AuthProvider, useAuth } from "@/lib/auth";
import { queryClient } from "@/lib/queries";
import { Platform } from "react-native";
import { ThemeProvider, type as typeScale, useTheme } from "@/lib/theme";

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
          // Material 3 small top app bar on Android; iOS keeps its own navigation bar.
          headerTitleStyle: Platform.OS === "ios" ? { fontWeight: "600", fontSize: 17 } : { fontSize: typeScale.titleLarge.fontSize, fontWeight: "400" },
          headerBackButtonDisplayMode: "minimal",
          contentStyle: { backgroundColor: c.bg },
          animation: Platform.OS === "ios" ? "default" : "slide_from_right",
        }}
      >
        <Stack.Protected guard={status === "signedOut"}>
          <Stack.Screen name="sign-in" options={{ headerShown: false, animation: "fade" }} />
        </Stack.Protected>
        <Stack.Protected guard={status === "locked"}>
          <Stack.Screen name="lock" options={{ headerShown: false, animation: "fade" }} />
        </Stack.Protected>
        <Stack.Protected guard={status === "signedIn" || status === "relocked"}>
          <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
          <Stack.Screen name="tx/[id]" options={{ title: "", presentation: "card" }} />
          <Stack.Screen name="tx/new" options={{ title: "New transaction", presentation: "modal", animation: "slide_from_bottom" }} />
          <Stack.Screen name="search" options={{ title: "Search", animation: "fade" }} />
          <Stack.Screen name="notifications" options={{ title: "Notifications" }} />
          <Stack.Screen name="duplicates" options={{ title: "" }} />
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
      {status === "relocked" && <LockCover />}
    </NavThemeProvider>
  );
}

export default function RootLayout() {
  return (
    <GestureHandlerRootView style={{ flex: 1 }}>
      <SafeAreaProvider>
        <ThemeProvider>
          <QueryClientProvider client={queryClient}>
            <AuthProvider>
              <ToastProvider>
                <DialogHost>
                  <Navigator />
                </DialogHost>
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
