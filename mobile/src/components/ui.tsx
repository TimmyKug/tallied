// Design-system primitives for the app, following Material 3 (m3.material.io). Pages use these
// and stay free of raw styling. Where iOS users expect their platform's own controls (switches,
// dialogs, chevrons on tappable rows), the components use those on iOS.

import DateTimePicker from "@react-native-community/datetimepicker";
import * as Haptics from "expo-haptics";
import {
  AppWindow,
  ArrowLeftRight,
  Banknote,
  Briefcase,
  Car,
  CarTaxiFront,
  Check,
  ChevronDown,
  ChevronRight,
  Circle,
  CircleAlert,
  Coffee,
  Coins,
  Dumbbell,
  Fuel,
  Gift,
  GraduationCap,
  HeartPulse,
  House,
  IdCard,
  KeyRound,
  Lamp,
  Landmark,
  Laptop,
  type LucideIcon,
  Package,
  Palette,
  PiggyBank,
  Pill,
  Plane,
  Receipt,
  Repeat,
  Search,
  ShieldCheck,
  Shirt,
  ShoppingBag,
  ShoppingBasket,
  Sofa,
  Stethoscope,
  Ticket,
  TrainFront,
  TrendingUp,
  Tv,
  Undo2,
  Utensils,
  Wallet,
  Wifi,
  X,
  Zap,
} from "lucide-react-native";
import { Children, createContext, isValidElement, type ReactNode, useContext, useEffect, useMemo, useState } from "react";
import {
  ActivityIndicator,
  Animated,
  FlatList,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
  type PressableProps,
  RefreshControl,
  ScrollView,
  type StyleProp,
  StyleSheet,
  Switch,
  Text,
  type TextProps,
  type TextStyle,
  TextInput,
  type TextInputProps,
  View,
  type ViewStyle,
} from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { date as fmtDate, initials, money, todayIso } from "@/lib/format";
import { alpha, type Colors, fonts, shape, type as typeScale, useTheme } from "@/lib/theme";

const ios = Platform.OS === "ios";

export const haptic = () => {
  if (Platform.OS !== "web") Haptics.selectionAsync().catch(() => {});
};

/** The colour behind the current content: outlined fields cut their label's notch out of it. */
const SurfaceCtx = createContext<string | null>(null);
export function useSurface() {
  const { c } = useTheme();
  return useContext(SurfaceCtx) ?? c.bg;
}
export const SurfaceProvider = SurfaceCtx.Provider;

/** Press feedback: Material ripple on Android, a dimmed state elsewhere. */
export function ripple(color: string): Pick<PressableProps, "android_ripple"> {
  return { android_ripple: { color: alpha(color, 0.12), foreground: true } };
}
const pressedStyle = (pressed: boolean, c: Colors): ViewStyle | false => pressed && Platform.OS !== "android" && { backgroundColor: alpha(c.text, 0.08) };

// --- text ----------------------------------------------------------------------------------

type Tone = "text" | "muted" | "faint" | "accent" | "pos" | "neg" | "posDim" | "negDim" | "warn" | "accentInk" | "onAccentSoft";
type Legacy = "body" | "small" | "caption" | "label" | "title" | "heading" | "display" | "hero" | "overline";
type Variant = Legacy | keyof typeof typeScale;

// The app's text roles on the Material 3 type scale.
const legacy: Record<Legacy, keyof typeof typeScale> = {
  body: "bodyLarge",
  small: "bodyMedium",
  caption: "bodySmall",
  label: "labelLarge",
  title: "titleMedium",
  heading: "headlineSmall",
  display: "headlineMedium",
  hero: "displayMedium",
  overline: "titleSmall",
};

function textStyle(v: Variant): TextStyle {
  const s: TextStyle = typeScale[v in legacy ? legacy[v as Legacy] : (v as keyof typeof typeScale)];
  // Material's letter spacing is tuned for Roboto; SF has its own tracking built in.
  return ios && (s.letterSpacing ?? 0) > 0 ? { ...s, letterSpacing: 0 } : s;
}

export function T({
  v = "body",
  tone = "text",
  weight,
  num,
  center,
  style,
  ...rest
}: TextProps & { v?: Variant; tone?: Tone; weight?: "medium" | "semibold" | "bold"; num?: boolean; center?: boolean }) {
  const { c } = useTheme();
  const color = tone === "text" ? c.text : c[tone];
  return (
    <Text
      {...rest}
      style={[textStyle(v), { color }, weight && fonts[weight], num && { fontVariant: ["tabular-nums"] }, center && { textAlign: "center" }, style]}
    />
  );
}

// --- layout --------------------------------------------------------------------------------

/** A scrolling page with optional pull-to-refresh and a large title (Material's large top app bar). */
export function Screen({
  title,
  subtitle,
  actions,
  children,
  onRefresh,
  refreshing,
  padded = true,
  scroll = true,
  footer,
}: {
  title?: string;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  onRefresh?: () => Promise<unknown> | void;
  refreshing?: boolean;
  padded?: boolean;
  scroll?: boolean;
  footer?: ReactNode;
}) {
  const { c } = useTheme();
  const [pulling, setPulling] = useState(false);
  const refresh = onRefresh
    ? async () => {
        setPulling(true);
        try {
          await onRefresh();
        } finally {
          setPulling(false);
        }
      }
    : undefined;
  const header = title ? <PageTitle title={title} subtitle={subtitle} actions={actions} /> : null;
  if (!scroll) {
    return (
      <SurfaceProvider value={c.bg}>
        <View style={{ flex: 1, backgroundColor: c.bg }}>
          {header && <View style={{ paddingHorizontal: 16 }}>{header}</View>}
          {children}
          {footer}
        </View>
      </SurfaceProvider>
    );
  }
  return (
    <SurfaceProvider value={c.bg}>
      <View style={{ flex: 1, backgroundColor: c.bg }}>
        <ScrollView
          style={{ flex: 1 }}
          contentContainerStyle={[padded && { paddingHorizontal: 16 }, { paddingBottom: 96, paddingTop: 4 }]}
          keyboardShouldPersistTaps="handled"
          refreshControl={
            refresh ? (
              <RefreshControl refreshing={!!refreshing || pulling} onRefresh={refresh} tintColor={c.accent} colors={[c.accent]} progressBackgroundColor={c.surfaceContainerHigh} />
            ) : undefined
          }
        >
          {header}
          {children}
        </ScrollView>
        {footer}
      </View>
    </SurfaceProvider>
  );
}

export function PageTitle({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginTop: 4, marginBottom: 20 }}>
      <View style={{ flex: 1 }}>
        <T v="headlineMedium" accessibilityRole="header">
          {title}
        </T>
        {subtitle ? (
          typeof subtitle === "string" ? (
            <T v="bodyMedium" tone="muted" style={{ marginTop: 4 }}>
              {subtitle}
            </T>
          ) : (
            subtitle
          )
        ) : null}
      </View>
      {actions && <View style={{ flexDirection: "row", gap: 4 }}>{actions}</View>}
    </View>
  );
}

export function Gap({ h = 12 }: { h?: number }) {
  return <View style={{ height: h }} />;
}

export function HStack({ children, gap = 8, style, align = "center" }: { children: ReactNode; gap?: number; style?: StyleProp<ViewStyle>; align?: ViewStyle["alignItems"] }) {
  return <View style={[{ flexDirection: "row", alignItems: align, gap }, style]}>{children}</View>;
}

/** Material 3 filled card on the page background. */
export function cardStyle(c: Colors, _dark?: boolean): ViewStyle {
  return { backgroundColor: c.card, borderRadius: 20 };
}

export function Card({ children, style, onPress }: { children: ReactNode; style?: StyleProp<ViewStyle>; onPress?: () => void }) {
  const { c } = useTheme();
  const body = onPress ? (
    <Pressable onPress={onPress} {...ripple(c.text)} style={({ pressed }) => [cardStyle(c), { overflow: "hidden" }, pressedStyle(pressed, c), style]}>
      {children}
    </Pressable>
  ) : (
    <View style={[cardStyle(c), style]}>{children}</View>
  );
  return <SurfaceProvider value={c.card}>{body}</SurfaceProvider>;
}

export function CardHeader({ title, subtitle, action, onAction }: { title: string; subtitle?: string; action?: string; onAction?: () => void }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "flex-start", gap: 12, paddingLeft: 16, paddingRight: 8, paddingTop: 16, paddingBottom: 8 }}>
      <View style={{ flex: 1, paddingRight: action ? 0 : 8 }}>
        <T v="titleMedium">{title}</T>
        {subtitle && (
          <T v="bodyMedium" tone="muted" style={{ marginTop: 2 }}>
            {subtitle}
          </T>
        )}
      </View>
      {action && <Button title={action} variant="ghost" size="sm" onPress={onAction} style={{ marginTop: -4 }} />}
    </View>
  );
}

export function Divider({ inset = 0 }: { inset?: number }) {
  const { c } = useTheme();
  return <View style={{ height: StyleSheet.hairlineWidth, backgroundColor: c.border, marginLeft: inset }} />;
}

/** Leading icon of a list row: in a tonal circle, as Android's own settings show them. */
export function RowIcon({ icon: Icon, danger }: { icon: LucideIcon; danger?: boolean }) {
  const { c } = useTheme();
  return (
    <View style={{ width: 40, height: 40, borderRadius: 20, alignItems: "center", justifyContent: "center", backgroundColor: danger ? c.errorContainer : c.secondaryContainer }}>
      <Icon size={20} color={danger ? c.onErrorContainer : c.onSecondaryContainer} />
    </View>
  );
}

/** A Material 3 list item: leading element, headline/supporting text, trailing element. */
export function Row({
  leading,
  title,
  subtitle,
  trailing,
  onPress,
  chevron,
  danger,
  icon,
}: {
  leading?: ReactNode;
  title: ReactNode;
  subtitle?: ReactNode;
  trailing?: ReactNode;
  onPress?: () => void;
  /** Shows that the row opens another screen (iOS convention; Android rows show nothing). */
  chevron?: boolean;
  danger?: boolean;
  icon?: LucideIcon;
}) {
  const { c } = useTheme();
  const body = (
    <>
      {icon ? <RowIcon icon={icon} danger={danger} /> : leading}
      <View style={{ flex: 1, minWidth: 0 }}>
        {typeof title === "string" ? (
          <T v="bodyLarge" numberOfLines={1} tone={danger ? "neg" : "text"}>
            {title}
          </T>
        ) : (
          title
        )}
        {subtitle ? (
          typeof subtitle === "string" ? (
            <T v="bodyMedium" tone="muted" numberOfLines={2}>
              {subtitle}
            </T>
          ) : (
            subtitle
          )
        ) : null}
      </View>
      {trailing}
      {chevron && ios && <ChevronRight size={18} color={c.faint} />}
    </>
  );
  const layout: ViewStyle = { flexDirection: "row", alignItems: "center", gap: 16, paddingHorizontal: 16, paddingVertical: 12, minHeight: 56 };
  // A row without an action is plain content: a disabled button would hide its own buttons from screen readers.
  if (!onPress) return <View style={layout}>{body}</View>;
  return (
    <Pressable onPress={onPress} {...ripple(c.text)} style={({ pressed }) => [layout, pressedStyle(pressed, c)]}>
      {body}
    </Pressable>
  );
}

/** Rows as a Material 3 Expressive list group: each row its own tile, the group's outer corners rounded. */
export function List({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const { c } = useTheme();
  const items = Children.toArray(children).filter(Boolean);
  return (
    <SurfaceProvider value={c.card}>
      <View style={[{ gap: 2 }, style]}>
        {items.map((child, i) => (
          <View
            key={i}
            style={{
              backgroundColor: c.card,
              overflow: "hidden",
              borderTopLeftRadius: i === 0 ? 20 : 4,
              borderTopRightRadius: i === 0 ? 20 : 4,
              borderBottomLeftRadius: i === items.length - 1 ? 20 : 4,
              borderBottomRightRadius: i === items.length - 1 ? 20 : 4,
            }}
          >
            {child}
          </View>
        ))}
      </View>
    </SurfaceProvider>
  );
}

/** List subheader. */
export function SectionLabel({ children, action, onAction }: { children: string; action?: string; onAction?: () => void }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", marginTop: 24, marginBottom: 8, paddingLeft: 16, minHeight: 32 }}>
      <T v="titleSmall" tone="accent" style={{ flex: 1 }} accessibilityRole="header">
        {children}
      </T>
      {action && <Button title={action} variant="ghost" size="sm" onPress={onAction} />}
    </View>
  );
}

// --- buttons -------------------------------------------------------------------------------

/** primary: filled · secondary: tonal · outline: outlined · ghost: text · danger: tonal error */
type ButtonVariant = "primary" | "secondary" | "outline" | "ghost" | "danger";

export function Button({
  title,
  onPress,
  variant = "secondary",
  size = "md",
  loading,
  disabled,
  icon: Icon,
  style,
  flex,
}: {
  title: string;
  onPress?: () => void;
  variant?: ButtonVariant;
  size?: "sm" | "md" | "lg";
  loading?: boolean;
  disabled?: boolean;
  icon?: LucideIcon;
  style?: StyleProp<ViewStyle>;
  flex?: boolean;
}) {
  const { c } = useTheme();
  const off = disabled || loading;
  const bg = off
    ? variant === "ghost" || variant === "outline"
      ? "transparent"
      : alpha(c.text, 0.12)
    : { primary: c.primary, secondary: c.secondaryContainer, outline: "transparent", ghost: "transparent", danger: c.errorContainer }[variant];
  const fg = off ? alpha(c.text, 0.38) : { primary: c.onPrimary, secondary: c.onSecondaryContainer, outline: c.primary, ghost: c.primary, danger: c.onErrorContainer }[variant];
  const h = size === "sm" ? 32 : size === "lg" ? 56 : 40;
  const pad = variant === "ghost" ? 12 : size === "lg" ? 24 : size === "sm" ? 14 : Icon ? 16 : 24;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled: !!off, busy: !!loading }}
      onPress={() => {
        haptic();
        onPress?.();
      }}
      disabled={off}
      {...ripple(fg)}
      style={({ pressed }) => [
        {
          height: h,
          paddingHorizontal: pad,
          borderRadius: h / 2,
          backgroundColor: bg,
          flexDirection: "row",
          alignItems: "center",
          justifyContent: "center",
          gap: 8,
          overflow: "hidden",
          borderWidth: variant === "outline" ? 1 : 0,
          borderColor: off ? alpha(c.text, 0.12) : c.outline,
        },
        pressed && Platform.OS !== "android" && { opacity: 0.85 },
        flex && { flex: 1 },
        style,
      ]}
    >
      {loading ? <ActivityIndicator size="small" color={fg} /> : Icon ? <Icon size={size === "lg" ? 22 : 18} color={fg} /> : null}
      <Text style={[textStyle(size === "lg" ? "titleMedium" : "labelLarge"), { color: fg }]} numberOfLines={1}>
        {title}
      </Text>
    </Pressable>
  );
}

export function IconButton({
  icon: Icon,
  label,
  onPress,
  tone = "muted",
  filled,
  badge,
  size = 40,
}: {
  icon: LucideIcon;
  label: string;
  onPress?: () => void;
  tone?: "muted" | "accent" | "text" | "neg";
  /** Filled (accent) or tonal (other tones) container. */
  filled?: boolean;
  badge?: boolean;
  size?: number;
}) {
  const { c } = useTheme();
  const color = filled ? (tone === "accent" ? c.onPrimary : c.onSecondaryContainer) : c[tone];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={() => {
        haptic();
        onPress?.();
      }}
      hitSlop={4}
      android_ripple={{ color: alpha(color, 0.12), borderless: !filled, radius: size / 2 }}
      style={({ pressed }) => ({
        width: size,
        height: size,
        borderRadius: size / 2,
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: filled ? (tone === "accent" ? c.primary : c.secondaryContainer) : pressed && Platform.OS !== "android" ? alpha(c.text, 0.08) : "transparent",
      })}
    >
      <Icon size={Math.round(size * 0.6)} color={color} />
      {badge && <View style={{ position: "absolute", top: size * 0.2, right: size * 0.2, width: 6, height: 6, borderRadius: 3, backgroundColor: c.error }} />}
    </Pressable>
  );
}

/** Floating action button; with `extended` it shows its label. */
export function Fab({ icon: Icon, label, onPress, extended }: { icon: LucideIcon; label: string; onPress: () => void; extended?: boolean }) {
  const { c } = useTheme();
  return (
    <View
      style={{
        position: "absolute",
        right: 16,
        bottom: 16,
        borderRadius: 16,
        backgroundColor: c.primaryContainer,
        ...Platform.select({
          ios: { shadowColor: "#000", shadowOpacity: 0.18, shadowRadius: 8, shadowOffset: { width: 0, height: 4 } },
          android: { elevation: 3 },
          default: { boxShadow: "0 1px 3px rgba(0,0,0,.3), 0 4px 8px 3px rgba(0,0,0,.15)" } as ViewStyle,
        }),
      }}
    >
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={label}
        onPress={() => {
          haptic();
          onPress();
        }}
        {...ripple(c.onPrimaryContainer)}
        style={({ pressed }) => ({
          height: 56,
          minWidth: 56,
          paddingHorizontal: extended ? 16 : 0,
          borderRadius: 16,
          overflow: "hidden",
          flexDirection: "row",
          alignItems: "center",
          justifyContent: "center",
          gap: 12,
          opacity: pressed && Platform.OS !== "android" ? 0.85 : 1,
        })}
      >
        <Icon size={24} color={c.onPrimaryContainer} />
        {extended && <Text style={[textStyle("labelLarge"), { color: c.onPrimaryContainer }]}>{label}</Text>}
      </Pressable>
    </View>
  );
}

// --- form controls -------------------------------------------------------------------------

/** Material 3 outlined text field. */
export function inputStyle(c: Colors, focus = false): TextStyle {
  return {
    minHeight: 56,
    borderRadius: shape.xs,
    borderWidth: focus ? 2 : 1,
    borderColor: focus ? c.primary : c.outline,
    backgroundColor: "transparent",
    // Keep the text still when the focused border gets thicker.
    paddingHorizontal: focus ? 15 : 16,
    ...textStyle("bodyLarge"),
    color: c.text,
    // The web build (development only) would draw the browser's focus outline on top.
    ...(Platform.OS === "web" ? ({ outlineStyle: "none" } as unknown as TextStyle) : {}),
  };
}

/** A field's label, which an outlined field shows in a notch of its border. */
const FieldLabel = createContext<string | null>(null);

function Notch({ label, focus, error }: { label: string | null; focus?: boolean; error?: boolean }) {
  const { c } = useTheme();
  const bg = useSurface();
  if (!label) return null;
  return (
    <View pointerEvents="none" style={{ position: "absolute", left: 12, top: -8, paddingHorizontal: 4, backgroundColor: bg }}>
      <Text style={[textStyle("bodySmall"), { color: error ? c.error : focus ? c.primary : c.muted }]} numberOfLines={1}>
        {label}
      </Text>
    </View>
  );
}

export function Input({ style, multiline, ...rest }: TextInputProps) {
  const { c } = useTheme();
  const label = useContext(FieldLabel);
  const [focus, setFocus] = useState(false);
  return (
    <View>
      <TextInput
        placeholderTextColor={c.muted}
        selectionColor={c.primary}
        cursorColor={c.primary}
        accessibilityLabel={label ?? undefined}
        {...rest}
        multiline={multiline}
        onFocus={(e) => {
          setFocus(true);
          rest.onFocus?.(e);
        }}
        onBlur={(e) => {
          setFocus(false);
          rest.onBlur?.(e);
        }}
        style={[inputStyle(c, focus), multiline && { minHeight: 112, paddingTop: 16, paddingBottom: 12, textAlignVertical: "top" }, style]}
      />
      <Notch label={label} focus={focus} />
    </View>
  );
}

/** An outlined field that opens something (a picker) instead of taking text. */
export function FieldButton({ onPress, children, accessibilityLabel }: { onPress: () => void; children: ReactNode; accessibilityLabel?: string }) {
  const { c } = useTheme();
  const label = useContext(FieldLabel);
  return (
    <View>
      <Pressable accessibilityRole="button" accessibilityLabel={accessibilityLabel ?? label ?? undefined} onPress={onPress} {...ripple(c.text)} style={[inputStyle(c), { flexDirection: "row", alignItems: "center", gap: 12, paddingRight: 12, overflow: "hidden" }]}>
        <View style={{ flex: 1, flexDirection: "row", alignItems: "center", gap: 12 }}>{children}</View>
        <ChevronDown size={20} color={c.muted} />
      </Pressable>
      <Notch label={label} />
    </View>
  );
}

/** Material 3 search bar: a pill on a tonal container. */
export function SearchInput({ value, onChangeText, placeholder = "Search", autoFocus, onSubmitEditing }: { value: string; onChangeText: (s: string) => void; placeholder?: string; autoFocus?: boolean; onSubmitEditing?: () => void }) {
  const { c } = useTheme();
  return (
    <View style={{ flexDirection: "row", alignItems: "center", gap: 12, height: 48, borderRadius: 24, paddingLeft: 16, paddingRight: 8, backgroundColor: c.surfaceContainerHigh }}>
      <Search size={20} color={c.muted} style={{ flexShrink: 0 }} />
      <TextInput
        value={value}
        onChangeText={onChangeText}
        placeholder={placeholder}
        placeholderTextColor={c.muted}
        selectionColor={c.primary}
        cursorColor={c.primary}
        autoFocus={autoFocus}
        autoCapitalize="none"
        autoCorrect={false}
        returnKeyType="search"
        onSubmitEditing={onSubmitEditing}
        style={[textStyle("bodyLarge"), { flex: 1, minWidth: 0, color: c.text, paddingVertical: 8, ...(Platform.OS === "web" ? ({ outlineStyle: "none" } as unknown as TextStyle) : {}) }]}
      />
      {value ? <IconButton icon={X} label="Clear search" size={36} onPress={() => onChangeText("")} /> : null}
    </View>
  );
}

/** A labelled form control. Text fields, selects and dates show the label in their border. */
export function Field({ label, hint, children, style }: { label: string; hint?: ReactNode; children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const only = Children.count(children) === 1 && isValidElement(children) ? children : null;
  const notched = only != null && (only.type === Input || only.type === Select || only.type === DateField || only.type === FieldButton);
  return (
    <View style={[{ marginBottom: 16, marginTop: notched ? 8 : 0 }, style]}>
      {!notched && (
        <T v="titleSmall" tone="muted" style={{ marginBottom: 8 }}>
          {label}
        </T>
      )}
      <FieldLabel.Provider value={notched ? label : null}>{children}</FieldLabel.Provider>
      {hint ? (
        typeof hint === "string" ? (
          <T v="bodySmall" tone="muted" style={{ marginTop: 4, paddingHorizontal: 16 }}>
            {hint}
          </T>
        ) : (
          hint
        )
      ) : null}
    </View>
  );
}

/** Material 3 switch (Android, web); iOS shows its own. */
export function Toggle({ value, onValueChange, disabled, label }: { value: boolean; onValueChange: (v: boolean) => void; disabled?: boolean; label?: string }) {
  const { c } = useTheme();
  const [pos] = useState(() => new Animated.Value(value ? 1 : 0));
  const [pressed, setPressed] = useState(false);
  useEffect(() => {
    Animated.timing(pos, { toValue: value ? 1 : 0, duration: 200, useNativeDriver: false }).start();
  }, [value, pos]);
  const change = (v: boolean) => {
    haptic();
    onValueChange(v);
  };
  if (ios) {
    return <Switch value={value} disabled={disabled} onValueChange={change} trackColor={{ false: c.surface3, true: c.primary }} ios_backgroundColor={c.surface3} accessibilityLabel={label} />;
  }
  // Thumb: 16 off, 24 on, 28 while pressed; its centre moves from 14 to 34 inside the 2-pt border.
  const size = pressed ? 28 : pos.interpolate({ inputRange: [0, 1], outputRange: [16, 24] });
  const left = pos.interpolate({ inputRange: [0, 1], outputRange: pressed ? [0, 20] : [6, 22] });
  const top = pressed ? 0 : pos.interpolate({ inputRange: [0, 1], outputRange: [6, 2] });
  return (
    <Pressable
      accessibilityRole="switch"
      accessibilityLabel={label}
      accessibilityState={{ checked: value, disabled }}
      disabled={disabled}
      onPress={() => change(!value)}
      onPressIn={() => setPressed(true)}
      onPressOut={() => setPressed(false)}
      hitSlop={8}
      style={{ opacity: disabled ? 0.38 : 1 }}
    >
      <View
        style={{
          width: 52,
          height: 32,
          borderRadius: 16,
          borderWidth: 2,
          borderColor: value ? c.primary : c.outline,
          backgroundColor: value ? c.primary : c.surfaceContainerHighest,
          justifyContent: "center",
        }}
      >
        <Animated.View
          style={{
            position: "absolute",
            width: size,
            height: size,
            borderRadius: 14,
            left,
            top,
            backgroundColor: value ? c.onPrimary : c.outline,
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          {value && <Check size={16} color={c.primary} strokeWidth={3} />}
        </Animated.View>
      </View>
    </Pressable>
  );
}

/** Label + switch row; the whole row toggles. */
export function ToggleRow({ title, subtitle, value, onValueChange }: { title: string; subtitle?: string; value: boolean; onValueChange: (v: boolean) => void }) {
  return <Row title={title} subtitle={subtitle} onPress={() => onValueChange(!value)} trailing={<Toggle value={value} onValueChange={onValueChange} label={title} />} />;
}

/** Material 3 segmented buttons. */
export function Segmented<V extends string>({ options, value, onChange, style }: { options: { value: V; label: string }[]; value: V; onChange: (v: V) => void; style?: StyleProp<ViewStyle> }) {
  const { c } = useTheme();
  // The selected segment shows a check mark when every segment has room for it.
  const [width, setWidth] = useState(0);
  const check = width / options.length >= 104;
  return (
    <View
      onLayout={(e) => setWidth(e.nativeEvent.layout.width)}
      style={[{ flexDirection: "row", height: 40, borderRadius: 20, borderWidth: 1, borderColor: c.outline, overflow: "hidden" }, style]}
      accessibilityRole="tablist"
    >
      {options.map((o, i) => {
        const on = o.value === value;
        return (
          <Pressable
            key={o.value}
            accessibilityRole="tab"
            accessibilityState={{ selected: on }}
            onPress={() => {
              haptic();
              onChange(o.value);
            }}
            {...ripple(c.text)}
            style={{
              flex: 1,
              flexDirection: "row",
              gap: 6,
              paddingHorizontal: 8,
              alignItems: "center",
              justifyContent: "center",
              backgroundColor: on ? c.secondaryContainer : "transparent",
              borderLeftWidth: i ? 1 : 0,
              borderLeftColor: c.outline,
            }}
          >
            {on && check && <Check size={18} color={c.onSecondaryContainer} />}
            <Text numberOfLines={1} style={[textStyle("labelLarge"), { color: on ? c.onSecondaryContainer : c.text }]}>
              {o.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

/** Material 3 filter chip. A `color` (a category's) tints it when selected. */
export function Chip({ label, selected, onPress, color, icon: Icon }: { label: string; selected?: boolean; onPress?: () => void; color?: string | null; icon?: LucideIcon }) {
  const { c } = useTheme();
  const fg = selected ? (color ? c.text : c.onSecondaryContainer) : c.muted;
  const Lead = selected && !Icon && !color ? Check : Icon;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: !!selected }}
      onPress={() => {
        haptic();
        onPress?.();
      }}
      {...ripple(c.text)}
      style={{
        flexDirection: "row",
        alignItems: "center",
        gap: 8,
        paddingLeft: Lead ? 8 : 16,
        paddingRight: 16,
        height: 32,
        borderRadius: shape.sm,
        overflow: "hidden",
        borderWidth: selected ? 0 : 1,
        borderColor: c.outlineVariant,
        backgroundColor: selected ? (color ? alpha(color, 0.2) : c.secondaryContainer) : "transparent",
      }}
    >
      {Lead && <Lead size={18} color={selected && color ? color : fg} />}
      <Text style={[textStyle("labelLarge"), { color: fg }]}>{label}</Text>
    </Pressable>
  );
}

/** Material 3 checkbox (display only: the row around it handles the tap). */
export function Checkbox({ checked }: { checked: boolean }) {
  const { c } = useTheme();
  return (
    <View
      style={{
        width: 18,
        height: 18,
        borderRadius: 2,
        borderWidth: checked ? 0 : 2,
        borderColor: c.muted,
        backgroundColor: checked ? c.primary : "transparent",
        alignItems: "center",
        justifyContent: "center",
        margin: 3,
      }}
    >
      {checked && <Check size={14} color={c.onPrimary} strokeWidth={3} />}
    </View>
  );
}

/** Material 3 exposed dropdown: an outlined field that opens a bottom sheet with the choices. */
export function Select<V extends string | number>({
  value,
  options,
  onChange,
  placeholder = "Choose…",
  title,
  allowNone,
  noneLabel = "None",
  searchable,
}: {
  value: V | null | undefined;
  options: { value: V; label: string; hint?: string; leading?: ReactNode }[];
  onChange: (v: V | null) => void;
  placeholder?: string;
  title?: string;
  allowNone?: boolean;
  noneLabel?: string;
  searchable?: boolean;
}) {
  const { c } = useTheme();
  const label = useContext(FieldLabel);
  const [open, setOpen] = useState(false);
  const current = options.find((o) => o.value === value);
  return (
    <>
      <View>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={label ?? title ?? placeholder}
          onPress={() => setOpen(true)}
          style={[inputStyle(c, open), { flexDirection: "row", alignItems: "center", gap: 12, paddingRight: 12 }]}
        >
          {current?.leading}
          <Text numberOfLines={1} style={[textStyle("bodyLarge"), { flex: 1, color: current || (allowNone && value == null) ? c.text : c.muted }]}>
            {current?.label ?? (allowNone && value == null ? noneLabel : placeholder)}
          </Text>
          <ChevronDown size={20} color={c.muted} />
        </Pressable>
        <Notch label={label} focus={open} />
      </View>
      <PickerSheet
        open={open}
        onClose={() => setOpen(false)}
        title={title ?? label ?? placeholder}
        options={allowNone ? [{ value: null, label: noneLabel }, ...options] : options}
        value={value ?? null}
        searchable={searchable ?? options.length > 8}
        onPick={(v) => {
          onChange(v as V | null);
          setOpen(false);
        }}
      />
    </>
  );
}

export function PickerSheet<V>({
  open,
  onClose,
  title,
  options,
  value,
  onPick,
  searchable,
  multi,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  options: { value: V; label: string; hint?: string; leading?: ReactNode }[];
  value: V | V[] | null;
  onPick: (v: V) => void;
  searchable?: boolean;
  multi?: boolean;
}) {
  const { c } = useTheme();
  const [q, setQ] = useState("");
  const close = () => {
    setQ("");
    onClose();
  };
  const shown = useMemo(() => {
    const s = q.trim().toLowerCase();
    return s ? options.filter((o) => o.label.toLowerCase().includes(s) || o.hint?.toLowerCase().includes(s)) : options;
  }, [q, options]);
  const isOn = (v: V) => (Array.isArray(value) ? value.includes(v) : value === v);
  return (
    <Sheet open={open} onClose={close} title={title} fill={options.length > 8}>
      {searchable && (
        <View style={{ paddingHorizontal: 16, paddingBottom: 8 }}>
          <SearchInput value={q} onChangeText={setQ} />
        </View>
      )}
      <FlatList
        data={shown}
        keyExtractor={(o, i) => `${String(o.value)}-${i}`}
        keyboardShouldPersistTaps="handled"
        style={{ flexGrow: 0 }}
        contentContainerStyle={{ paddingBottom: 12 }}
        renderItem={({ item }) => {
          const on = isOn(item.value);
          return (
            <Pressable
              accessibilityRole={multi ? "checkbox" : "radio"}
              accessibilityState={{ checked: on }}
              onPress={() => {
                haptic();
                if (!multi) setQ("");
                onPick(item.value);
              }}
              {...ripple(c.text)}
              style={({ pressed }) => [{ flexDirection: "row", alignItems: "center", gap: 16, paddingHorizontal: 24, paddingVertical: 8, minHeight: 56 }, on && !multi && { backgroundColor: c.secondaryContainer }, pressedStyle(pressed, c)]}
            >
              {multi && <Checkbox checked={on} />}
              {item.leading}
              <View style={{ flex: 1 }}>
                <T v="bodyLarge" numberOfLines={1} style={on && !multi ? { color: c.onSecondaryContainer } : undefined}>
                  {item.label}
                </T>
                {item.hint && (
                  <T v="bodyMedium" tone="muted" numberOfLines={1}>
                    {item.hint}
                  </T>
                )}
              </View>
              {on && !multi && <Check size={20} color={c.onSecondaryContainer} />}
            </Pressable>
          );
        }}
        ListEmptyComponent={
          <T tone="muted" center style={{ padding: 24 }}>
            Nothing matches.
          </T>
        }
      />
    </Sheet>
  );
}

/** A date field (YYYY-MM-DD) with the platform date picker. */
export function DateField({ value, onChange, placeholder = "Pick a date", clearable }: { value: string | null | undefined; onChange: (v: string | null) => void; placeholder?: string; clearable?: boolean }) {
  const { c, dark } = useTheme();
  const label = useContext(FieldLabel);
  const [open, setOpen] = useState(false);
  if (Platform.OS === "web") {
    return <Input value={value ?? ""} onChangeText={(t) => onChange(t || null)} placeholder="YYYY-MM-DD" />;
  }
  const d = value ? new Date(`${value}T12:00:00`) : new Date();
  return (
    <>
      <View>
        <Pressable accessibilityRole="button" accessibilityLabel={label ?? placeholder} onPress={() => setOpen(true)} style={[inputStyle(c, open), { flexDirection: "row", alignItems: "center", paddingRight: 8 }]}>
          <Text style={[textStyle("bodyLarge"), { flex: 1, color: value ? c.text : c.muted }]}>{value ? fmtDate(value, "long") : placeholder}</Text>
          {clearable && value ? <IconButton icon={X} label="Clear date" size={36} onPress={() => onChange(null)} /> : null}
        </Pressable>
        <Notch label={label} focus={open} />
      </View>
      {open && Platform.OS === "android" && (
        <DateTimePicker
          value={d}
          mode="date"
          onChange={(e, picked) => {
            setOpen(false);
            if (e.type === "set" && picked) onChange(todayIso(picked));
          }}
        />
      )}
      {ios && (
        <Sheet open={open} onClose={() => setOpen(false)} title={label ?? "Date"}>
          <View style={{ alignItems: "center", paddingBottom: 16 }}>
            <DateTimePicker value={d} mode="date" display="inline" accentColor={c.primary} themeVariant={dark ? "dark" : "light"} onChange={(_, picked) => picked && onChange(todayIso(picked))} />
            <Button title="Done" variant="primary" onPress={() => setOpen(false)} style={{ alignSelf: "stretch", marginHorizontal: 24 }} />
          </View>
        </Sheet>
      )}
    </>
  );
}

// --- data display --------------------------------------------------------------------------

export function Money({
  value,
  currency = "EUR",
  signed,
  colored,
  compact,
  v = "body",
  weight,
  tone,
  style,
}: {
  value: string | number | null | undefined;
  currency?: string;
  signed?: boolean;
  colored?: boolean;
  compact?: boolean;
  v?: Variant;
  weight?: "medium" | "semibold" | "bold";
  tone?: Tone;
  style?: StyleProp<TextStyle>;
}) {
  const n = value == null ? 0 : Number(value);
  const t: Tone = tone ?? (colored && n > 0 ? "pos" : colored && n < 0 ? "neg" : "text");
  return (
    <T v={v} tone={t} weight={weight} num numberOfLines={1} style={style}>
      {money(value, currency, { sign: signed, compact })}
    </T>
  );
}

/** A small status label. */
export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "accent" | "pos" | "neg" | "warn" }) {
  const { c } = useTheme();
  const map = {
    neutral: [c.surfaceContainerHighest, c.muted],
    accent: [c.secondaryContainer, c.onSecondaryContainer],
    pos: [c.posContainer, c.onPosContainer],
    neg: [c.errorContainer, c.onErrorContainer],
    warn: [c.warnContainer, c.onWarnContainer],
  } as const;
  const [bg, fg] = map[tone];
  return (
    <View style={{ backgroundColor: bg, borderRadius: shape.sm, paddingHorizontal: 8, paddingVertical: 2, alignSelf: "flex-start" }}>
      <Text style={[textStyle("labelMedium"), { color: fg }]}>{children}</Text>
    </View>
  );
}

/** Material 3 linear progress indicator (with the track's gap and stop dot). */
export function Progress({ value, color, height = 6 }: { value: number; color?: string | null; height?: number }) {
  const { c } = useTheme();
  const v = Math.max(0, Math.min(100, value || 0));
  const [anim] = useState(() => new Animated.Value(0));
  const [w, setW] = useState(0);
  useEffect(() => {
    Animated.timing(anim, { toValue: v, duration: 700, useNativeDriver: false }).start();
  }, [v, anim]);
  const fill = value > 100 ? c.error : value > 85 ? c.warn : (color ?? c.primary);
  const gap = v > 0 && v < 100 ? 4 : 0;
  const width = anim.interpolate({ inputRange: [0, 100], outputRange: [0, w] });
  return (
    <View
      accessibilityRole="progressbar"
      accessibilityValue={{ min: 0, max: 100, now: Math.round(v) }}
      onLayout={(e) => setW(e.nativeEvent.layout.width)}
      style={{ height, flexDirection: "row" }}
    >
      <Animated.View style={{ height, borderRadius: height / 2, backgroundColor: fill, width }} />
      <View style={{ width: gap }} />
      <View style={{ flex: 1, height, borderRadius: height / 2, backgroundColor: c.secondaryContainer, alignItems: "flex-end", justifyContent: "center", paddingRight: (height - 4) / 2 }}>
        {v < 100 && <View style={{ width: 4, height: 4, borderRadius: 2, backgroundColor: fill }} />}
      </View>
    </View>
  );
}

const ICONS: Record<string, LucideIcon> = {
  banknote: Banknote,
  house: House,
  "shopping-basket": ShoppingBasket,
  utensils: Utensils,
  "train-front": TrainFront,
  car: Car,
  "shopping-bag": ShoppingBag,
  "heart-pulse": HeartPulse,
  repeat: Repeat,
  "shield-check": ShieldCheck,
  ticket: Ticket,
  "graduation-cap": GraduationCap,
  gift: Gift,
  landmark: Landmark,
  "piggy-bank": PiggyBank,
  wallet: Wallet,
  transfer: ArrowLeftRight,
  briefcase: Briefcase,
  "undo-2": Undo2,
  "trending-up": TrendingUp,
  coins: Coins,
  "key-round": KeyRound,
  zap: Zap,
  wifi: Wifi,
  sofa: Sofa,
  package: Package,
  coffee: Coffee,
  fuel: Fuel,
  "car-taxi-front": CarTaxiFront,
  shirt: Shirt,
  laptop: Laptop,
  lamp: Lamp,
  pill: Pill,
  stethoscope: Stethoscope,
  dumbbell: Dumbbell,
  tv: Tv,
  "app-window": AppWindow,
  "id-card": IdCard,
  plane: Plane,
  palette: Palette,
  receipt: Receipt,
};
export const ICON_NAMES = Object.keys(ICONS);

/** A category's icon in a circle of its colour. */
export function CategoryDot({ icon, color, size = "md" }: { icon?: string | null; color?: string | null; size?: "sm" | "md" | "lg" }) {
  const { c, dark } = useTheme();
  const Icon = (icon && ICONS[icon]) || Circle;
  const col = color ?? c.outline;
  const box = size === "sm" ? 28 : size === "md" ? 40 : 48;
  return (
    <View style={{ width: box, height: box, borderRadius: box / 2, backgroundColor: alpha(col, dark ? 0.22 : 0.16), alignItems: "center", justifyContent: "center" }}>
      <Icon size={size === "sm" ? 15 : size === "md" ? 20 : 24} color={col} strokeWidth={2} />
    </View>
  );
}

/** A circular avatar with someone's initials. */
export function Initials({ name, color, size = 40 }: { name: string; color?: string | null; size?: number }) {
  const { c, dark } = useTheme();
  return (
    <View style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: color ? alpha(color, dark ? 0.22 : 0.16) : c.primaryContainer, alignItems: "center", justifyContent: "center" }}>
      <Text style={[fonts.medium, { fontSize: size * 0.38, color: color ?? c.onPrimaryContainer }]}>{initials(name)}</Text>
    </View>
  );
}

export function Dot({ color, size = 10 }: { color?: string | null; size?: number }) {
  const { c } = useTheme();
  return <View style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: color ?? c.outline }} />;
}

export function Skeleton({ height = 16, width, radius = 8, style }: { height?: number; width?: ViewStyle["width"]; radius?: number; style?: StyleProp<ViewStyle> }) {
  const { c } = useTheme();
  const [pulse] = useState(() => new Animated.Value(0.5));
  useEffect(() => {
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(pulse, { toValue: 1, duration: 700, useNativeDriver: true }),
        Animated.timing(pulse, { toValue: 0.5, duration: 700, useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [pulse]);
  return <Animated.View style={[{ height, width, borderRadius: radius, backgroundColor: c.surfaceContainerHighest, opacity: pulse }, style]} />;
}

/** Placeholder list while a screen loads, shaped like a list group. */
export function LoadingList({ rows = 6 }: { rows?: number }) {
  return (
    <View style={{ gap: 2 }}>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} height={64} radius={i === 0 || i === rows - 1 ? 20 : 4} />
      ))}
    </View>
  );
}

export function Empty({ icon: Icon, title, children, action }: { icon: LucideIcon; title: string; children?: ReactNode; action?: ReactNode }) {
  const { c } = useTheme();
  return (
    <View style={{ alignItems: "center", paddingHorizontal: 24, paddingVertical: 48 }}>
      <View style={{ width: 72, height: 72, borderRadius: 36, backgroundColor: c.secondaryContainer, alignItems: "center", justifyContent: "center", marginBottom: 16 }}>
        <Icon size={32} color={c.onSecondaryContainer} />
      </View>
      <T v="titleLarge" center>
        {title}
      </T>
      {children ? (
        <T v="bodyMedium" tone="muted" center style={{ marginTop: 8, maxWidth: 320 }}>
          {children}
        </T>
      ) : null}
      {action && <View style={{ marginTop: 24 }}>{action}</View>}
    </View>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  const { c } = useTheme();
  if (!error) return null;
  return (
    <View style={{ flexDirection: "row", gap: 12, alignItems: "flex-start", backgroundColor: c.errorContainer, borderRadius: shape.md, padding: 12, marginVertical: 8 }}>
      <CircleAlert size={20} color={c.onErrorContainer} />
      <T v="bodyMedium" style={{ flex: 1, color: c.onErrorContainer }}>
        {error instanceof Error ? error.message : String(error)}
      </T>
    </View>
  );
}

/** Full-screen error with a retry button (failed loads). */
export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { c } = useTheme();
  return (
    <View style={{ alignItems: "center", paddingHorizontal: 24, paddingVertical: 48 }}>
      <View style={{ width: 72, height: 72, borderRadius: 36, backgroundColor: c.errorContainer, alignItems: "center", justifyContent: "center", marginBottom: 16 }}>
        <CircleAlert size={32} color={c.onErrorContainer} />
      </View>
      <T v="titleLarge" center>
        Couldn't load this
      </T>
      <T v="bodyMedium" tone="muted" center style={{ marginTop: 8, maxWidth: 320 }}>
        {error instanceof Error ? error.message : String(error)}
      </T>
      {onRetry && <Button title="Try again" variant="primary" onPress={onRetry} style={{ marginTop: 24 }} />}
    </View>
  );
}

// --- overlays ------------------------------------------------------------------------------

/** Material 3 modal bottom sheet: the scrim or the close button dismisses it. */
export function Sheet({
  open,
  onClose,
  title,
  children,
  fill,
  footer,
}: {
  open: boolean;
  onClose: () => void;
  title?: ReactNode;
  children: ReactNode;
  /** Take most of the screen height (long lists, forms). */
  fill?: boolean;
  footer?: ReactNode;
}) {
  const { c } = useTheme();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={open} transparent animationType="slide" onRequestClose={onClose} statusBarTranslucent navigationBarTranslucent>
      <KeyboardAvoidingView behavior={ios ? "padding" : "height"} style={{ flex: 1 }}>
        <Pressable style={[StyleSheet.absoluteFill, { backgroundColor: c.overlay }]} onPress={onClose} accessibilityLabel="Close" />
        <View style={{ flex: 1 }} pointerEvents="box-none" />
        <SurfaceProvider value={c.surfaceContainerLow}>
          <View
            style={{
              backgroundColor: c.surfaceContainerLow,
              borderTopLeftRadius: shape.xl,
              borderTopRightRadius: shape.xl,
              maxHeight: "92%",
              ...(fill ? { height: "88%" } : {}),
              paddingBottom: Math.max(insets.bottom, 12),
            }}
          >
            <View style={{ alignItems: "center", paddingTop: 16, paddingBottom: title !== undefined ? 4 : 16 }}>
              <View style={{ width: 32, height: 4, borderRadius: 2, backgroundColor: alpha(c.muted, 0.4) }} />
            </View>
            {title !== undefined && (
              <View style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingLeft: 24, paddingRight: 12, paddingTop: 4, paddingBottom: 12 }}>
                <View style={{ flex: 1 }}>{typeof title === "string" ? <T v="titleLarge">{title}</T> : title}</View>
                <IconButton icon={X} label="Close" onPress={onClose} />
              </View>
            )}
            {children}
            {footer}
          </View>
        </SurfaceProvider>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** Scrollable body for a Sheet holding a form. */
export function SheetBody({ children }: { children: ReactNode }) {
  return (
    <ScrollView style={{ flexGrow: 0 }} contentContainerStyle={{ paddingHorizontal: 24, paddingBottom: 16 }} keyboardShouldPersistTaps="handled">
      {children}
    </ScrollView>
  );
}

/** Colour swatches. */
export function ColorPicker({ value, onChange, colors }: { value: string | null | undefined; onChange: (c: string) => void; colors: string[] }) {
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
      {colors.map((col) => {
        const on = value === col;
        return (
          <Pressable
            key={col}
            accessibilityRole="radio"
            accessibilityState={{ checked: on }}
            accessibilityLabel={col}
            onPress={() => {
              haptic();
              onChange(col);
            }}
            style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: col, alignItems: "center", justifyContent: "center" }}
          >
            {on && <Check size={20} color="#ffffff" strokeWidth={3} />}
          </Pressable>
        );
      })}
    </View>
  );
}

export { ICONS };
