// Material 3 navigation bar for the tabs: an active indicator pill behind the selected icon.

import type { BottomTabBarProps } from "expo-router/js-tabs";
import { useEffect, useState } from "react";
import { Animated, Platform, Pressable, Text, View } from "react-native";
import { alpha, type as typeScale, useTheme } from "@/lib/theme";
import { haptic } from "./ui";

function Item({ label, focused, icon, onPress, onLongPress }: { label: string; focused: boolean; icon: (color: string) => React.ReactNode; onPress: () => void; onLongPress: () => void }) {
  const { c } = useTheme();
  const [on] = useState(() => new Animated.Value(focused ? 1 : 0));
  useEffect(() => {
    Animated.timing(on, { toValue: focused ? 1 : 0, duration: 200, useNativeDriver: true }).start();
  }, [focused, on]);
  return (
    <Pressable
      accessibilityRole="tab"
      accessibilityState={{ selected: focused }}
      accessibilityLabel={label}
      onPress={onPress}
      onLongPress={onLongPress}
      style={{ flex: 1, alignItems: "center", paddingTop: 12, paddingBottom: 16, gap: 4 }}
    >
      <View style={{ width: 64, height: 32, alignItems: "center", justifyContent: "center" }}>
        <Animated.View
          style={{
            position: "absolute",
            width: 64,
            height: 32,
            borderRadius: 16,
            backgroundColor: c.secondaryContainer,
            opacity: on,
            transform: [{ scaleX: on.interpolate({ inputRange: [0, 1], outputRange: [0.5, 1] }) }],
          }}
        />
        <View style={{ zIndex: 1 }}>{icon(focused ? c.onSecondaryContainer : c.muted)}</View>
      </View>
      <Text numberOfLines={1} style={[typeScale.labelMedium, { color: focused ? c.text : c.muted }]}>
        {label}
      </Text>
    </Pressable>
  );
}

export function NavBar({ state, descriptors, emitter, navigateToTab, insets }: BottomTabBarProps) {
  const { c } = useTheme();
  return (
    <View
      accessibilityRole="tablist"
      style={{
        flexDirection: "row",
        backgroundColor: c.surfaceContainer,
        paddingBottom: insets.bottom,
        // A hairline where the bar meets an equally dark page (dark theme).
        borderTopWidth: Platform.OS === "ios" ? 0.5 : 0,
        borderTopColor: alpha(c.outlineVariant, 0.6),
      }}
    >
      {state.routes.map((route, index) => {
        const focused = index === state.index;
        const { options } = descriptors[route.key];
        const label = typeof options.title === "string" ? options.title : route.name;
        return (
          <Item
            key={route.key}
            label={label}
            focused={focused}
            icon={(color) => options.tabBarIcon?.({ focused, color, size: 24 })}
            onPress={() => {
              haptic();
              const event = emitter.emit({ type: "tabPress", target: route.key, canPreventDefault: true });
              if (!focused && !event.defaultPrevented) navigateToTab(route.key);
            }}
            onLongPress={() => emitter.emit({ type: "tabLongPress", target: route.key })}
          />
        );
      })}
    </View>
  );
}
