// Design-system primitives for the app. Pages use these and stay free of raw styling.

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
import { type ReactNode, useEffect, useMemo, useState } from "react";
import {
  ActivityIndicator,
  Animated,
  FlatList,
  KeyboardAvoidingView,
  Modal,
  Platform,
  Pressable,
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
import { alpha, type Colors, fonts, useTheme } from "@/lib/theme";

export const haptic = () => {
  if (Platform.OS !== "web") Haptics.selectionAsync().catch(() => {});
};

// --- text ----------------------------------------------------------------------------------

type Tone = "text" | "muted" | "faint" | "accent" | "pos" | "neg" | "warn" | "accentInk";
type Variant = "body" | "small" | "caption" | "label" | "title" | "heading" | "display" | "hero" | "overline";

const variants: Record<Variant, TextStyle> = {
  body: { fontFamily: fonts.sans, fontSize: 15, lineHeight: 21 },
  small: { fontFamily: fonts.sans, fontSize: 13, lineHeight: 18 },
  caption: { fontFamily: fonts.sans, fontSize: 11.5, lineHeight: 15 },
  label: { fontFamily: fonts.medium, fontSize: 13, lineHeight: 18 },
  title: { fontFamily: fonts.semibold, fontSize: 16, lineHeight: 21, letterSpacing: -0.2 },
  heading: { fontFamily: fonts.display, fontSize: 28, lineHeight: 32 },
  display: { fontFamily: fonts.display, fontSize: 36, lineHeight: 40, letterSpacing: -0.5 },
  hero: { fontFamily: fonts.display, fontSize: 56, lineHeight: 60, letterSpacing: -1 },
  overline: { fontFamily: fonts.medium, fontSize: 11.5, lineHeight: 15, letterSpacing: 0.8, textTransform: "uppercase" },
};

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
  const color = tone === "text" ? c.text : tone === "accentInk" ? c.accentInk : c[tone];
  return (
    <Text
      {...rest}
      style={[
        variants[v],
        { color },
        weight && { fontFamily: fonts[weight] },
        num && { fontVariant: ["tabular-nums"] },
        center && { textAlign: "center" },
        style,
      ]}
    />
  );
}

// --- layout --------------------------------------------------------------------------------

/** A scrolling page with optional pull-to-refresh and a large serif title. */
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
      <View style={{ flex: 1, backgroundColor: c.bg }}>
        {header && <View style={{ paddingHorizontal: 16 }}>{header}</View>}
        {children}
        {footer}
      </View>
    );
  }
  return (
    <View style={{ flex: 1, backgroundColor: c.bg }}>
      <ScrollView
        style={{ flex: 1 }}
        contentContainerStyle={[padded && { paddingHorizontal: 16 }, { paddingBottom: 40, paddingTop: 4 }]}
        keyboardShouldPersistTaps="handled"
        refreshControl={
          refresh ? (
            <RefreshControl refreshing={!!refreshing || pulling} onRefresh={refresh} tintColor={c.accent} colors={[c.accent]} progressBackgroundColor={c.surface} />
          ) : undefined
        }
      >
        {header}
        {children}
      </ScrollView>
      {footer}
    </View>
  );
}

export function PageTitle({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "flex-end", gap: 12, marginTop: 8, marginBottom: 18 }}>
      <View style={{ flex: 1 }}>
        <T v="display" accessibilityRole="header">
          {title}
        </T>
        {subtitle ? (
          typeof subtitle === "string" ? (
            <T v="small" tone="muted" style={{ marginTop: 4 }}>
              {subtitle}
            </T>
          ) : (
            subtitle
          )
        ) : null}
      </View>
      {actions && <View style={{ flexDirection: "row", gap: 8 }}>{actions}</View>}
    </View>
  );
}

export function Gap({ h = 12 }: { h?: number }) {
  return <View style={{ height: h }} />;
}

export function HStack({ children, gap = 8, style, align = "center" }: { children: ReactNode; gap?: number; style?: StyleProp<ViewStyle>; align?: ViewStyle["alignItems"] }) {
  return <View style={[{ flexDirection: "row", alignItems: align, gap }, style]}>{children}</View>;
}

export function cardStyle(c: Colors, dark: boolean): ViewStyle {
  return {
    backgroundColor: c.surface,
    borderRadius: 20,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: c.border,
    ...(dark
      ? {}
      : Platform.select({
          ios: { shadowColor: c.shadow, shadowOpacity: 0.08, shadowRadius: 14, shadowOffset: { width: 0, height: 6 } },
          android: { elevation: 1.5 },
          default: { boxShadow: "0 1px 2px #1a140a0d, 0 8px 24px -12px #1a140a1f" } as ViewStyle,
        })),
  };
}

export function Card({ children, style, onPress }: { children: ReactNode; style?: StyleProp<ViewStyle>; onPress?: () => void }) {
  const { c, dark } = useTheme();
  if (onPress) {
    return (
      <Pressable onPress={onPress} style={({ pressed }) => [cardStyle(c, dark), pressed && { opacity: 0.85 }, style]}>
        {children}
      </Pressable>
    );
  }
  return <View style={[cardStyle(c, dark), style]}>{children}</View>;
}

export function CardHeader({ title, subtitle, action, onAction }: { title: string; subtitle?: string; action?: string; onAction?: () => void }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "flex-start", gap: 12, paddingHorizontal: 18, paddingTop: 16, paddingBottom: 10 }}>
      <View style={{ flex: 1 }}>
        <T v="title">{title}</T>
        {subtitle && (
          <T v="small" tone="muted" style={{ marginTop: 2 }}>
            {subtitle}
          </T>
        )}
      </View>
      {action && (
        <Pressable onPress={onAction} hitSlop={10}>
          <T v="label" tone="accent">
            {action}
          </T>
        </Pressable>
      )}
    </View>
  );
}

export function Divider({ inset = 0 }: { inset?: number }) {
  const { c } = useTheme();
  return <View style={{ height: StyleSheet.hairlineWidth, backgroundColor: c.border, marginLeft: inset }} />;
}

/** A tappable list row: leading element, title/subtitle, trailing value and chevron. */
export function Row({
  leading,
  title,
  subtitle,
  trailing,
  onPress,
  chevron,
  danger,
  icon: Icon,
}: {
  leading?: ReactNode;
  title: ReactNode;
  subtitle?: ReactNode;
  trailing?: ReactNode;
  onPress?: () => void;
  chevron?: boolean;
  danger?: boolean;
  icon?: LucideIcon;
}) {
  const { c } = useTheme();
  return (
    <Pressable
      onPress={onPress}
      disabled={!onPress}
      android_ripple={onPress ? { color: c.surface3 } : undefined}
      style={({ pressed }) => [{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16, paddingVertical: 12, minHeight: 52 }, pressed && Platform.OS === "ios" && { backgroundColor: c.surface2 }]}
    >
      {Icon ? (
        <View style={{ width: 34, height: 34, borderRadius: 10, alignItems: "center", justifyContent: "center", backgroundColor: danger ? alpha(c.neg, 0.12) : c.surface2 }}>
          <Icon size={18} color={danger ? c.neg : c.muted} />
        </View>
      ) : (
        leading
      )}
      <View style={{ flex: 1, minWidth: 0 }}>
        {typeof title === "string" ? (
          <T weight="medium" numberOfLines={1} tone={danger ? "neg" : "text"}>
            {title}
          </T>
        ) : (
          title
        )}
        {subtitle ? (
          typeof subtitle === "string" ? (
            <T v="small" tone="muted" numberOfLines={2}>
              {subtitle}
            </T>
          ) : (
            subtitle
          )
        ) : null}
      </View>
      {trailing}
      {chevron && <ChevronRight size={18} color={c.faint} />}
    </Pressable>
  );
}

/** Group of rows on a card with hairline dividers. */
export function List({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const items = (Array.isArray(children) ? children.flat() : [children]).filter(Boolean);
  return (
    <Card style={[{ overflow: "hidden" }, style]}>
      {items.map((child, i) => (
        <View key={i}>
          {i > 0 && <Divider inset={16} />}
          {child}
        </View>
      ))}
    </Card>
  );
}

export function SectionLabel({ children, action, onAction }: { children: string; action?: string; onAction?: () => void }) {
  return (
    <View style={{ flexDirection: "row", alignItems: "center", marginTop: 22, marginBottom: 8, paddingHorizontal: 4 }}>
      <T v="overline" tone="faint" style={{ flex: 1 }}>
        {children}
      </T>
      {action && (
        <Pressable onPress={onAction} hitSlop={10}>
          <T v="label" tone="accent">
            {action}
          </T>
        </Pressable>
      )}
    </View>
  );
}

// --- buttons -------------------------------------------------------------------------------

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";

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
  const bg = { primary: c.accent, secondary: c.surface2, ghost: "transparent", danger: alpha(c.neg, 0.12) }[variant];
  const fg = { primary: c.accentInk, secondary: c.text, ghost: c.muted, danger: c.neg }[variant];
  const h = size === "sm" ? 34 : size === "lg" ? 52 : 44;
  return (
    <Pressable
      accessibilityRole="button"
      onPress={() => {
        haptic();
        onPress?.();
      }}
      disabled={disabled || loading}
      style={({ pressed }) => [
        {
          height: h,
          paddingHorizontal: size === "sm" ? 12 : 18,
          borderRadius: size === "lg" ? 16 : 12,
          backgroundColor: bg,
          flexDirection: "row",
          alignItems: "center",
          justifyContent: "center",
          gap: 8,
          borderWidth: variant === "secondary" ? StyleSheet.hairlineWidth : 0,
          borderColor: c.border,
          opacity: disabled ? 0.5 : 1,
          transform: [{ scale: pressed ? 0.98 : 1 }],
        },
        flex && { flex: 1 },
        style,
      ]}
    >
      {loading ? <ActivityIndicator size="small" color={fg} /> : Icon ? <Icon size={size === "sm" ? 15 : 18} color={fg} /> : null}
      <Text style={{ color: fg, fontFamily: fonts.semibold, fontSize: size === "sm" ? 13 : 15 }} numberOfLines={1}>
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
  filled?: boolean;
  badge?: boolean;
  size?: number;
}) {
  const { c } = useTheme();
  const color = c[tone];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={() => {
        haptic();
        onPress?.();
      }}
      hitSlop={6}
      style={({ pressed }) => ({
        width: size,
        height: size,
        borderRadius: size / 2.8,
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: filled ? (tone === "accent" ? c.accent : c.surface2) : pressed ? c.surface2 : "transparent",
      })}
    >
      <Icon size={size * 0.47} color={filled && tone === "accent" ? c.accentInk : color} />
      {badge && <View style={{ position: "absolute", top: size * 0.2, right: size * 0.2, width: 9, height: 9, borderRadius: 5, backgroundColor: c.accent, borderWidth: 2, borderColor: c.bg }} />}
    </Pressable>
  );
}

/** Floating action button. */
export function Fab({ icon: Icon, label, onPress }: { icon: LucideIcon; label: string; onPress: () => void }) {
  const { c } = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={() => {
        haptic();
        onPress();
      }}
      style={({ pressed }) => ({
        position: "absolute",
        right: 18,
        bottom: 18,
        width: 58,
        height: 58,
        borderRadius: 20,
        backgroundColor: c.accent,
        alignItems: "center",
        justifyContent: "center",
        transform: [{ scale: pressed ? 0.95 : 1 }],
        ...Platform.select({
          ios: { shadowColor: "#000", shadowOpacity: 0.2, shadowRadius: 12, shadowOffset: { width: 0, height: 6 } },
          android: { elevation: 6 },
          default: {},
        }),
      })}
    >
      <Icon size={26} color={c.accentInk} />
    </Pressable>
  );
}

// --- form controls -------------------------------------------------------------------------

export function inputStyle(c: Colors): TextStyle {
  return {
    minHeight: 46,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: c.border,
    backgroundColor: c.surface2,
    paddingHorizontal: 14,
    fontSize: 15,
    fontFamily: fonts.sans,
    color: c.text,
    // The web build (development only) would draw the browser's focus outline on top.
    ...(Platform.OS === "web" ? { outlineWidth: 0 } : {}),
  };
}

export function Input({ style, multiline, ...rest }: TextInputProps) {
  const { c } = useTheme();
  const [focus, setFocus] = useState(false);
  return (
    <TextInput
      placeholderTextColor={c.faint}
      selectionColor={c.accent}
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
      style={[inputStyle(c), multiline && { minHeight: 90, paddingTop: 12, textAlignVertical: "top" }, focus && { borderColor: c.accent }, style]}
    />
  );
}

export function SearchInput({ value, onChangeText, placeholder = "Search…", autoFocus, onSubmitEditing }: { value: string; onChangeText: (s: string) => void; placeholder?: string; autoFocus?: boolean; onSubmitEditing?: () => void }) {
  const { c } = useTheme();
  return (
    <View style={[inputStyle(c), { flexDirection: "row", alignItems: "center", gap: 8, paddingHorizontal: 12 }]}>
      <Search size={17} color={c.faint} />
      <TextInput
        value={value}
        onChangeText={onChangeText}
        placeholder={placeholder}
        placeholderTextColor={c.faint}
        selectionColor={c.accent}
        autoFocus={autoFocus}
        autoCapitalize="none"
        autoCorrect={false}
        returnKeyType="search"
        onSubmitEditing={onSubmitEditing}
        style={{ flex: 1, fontSize: 15, fontFamily: fonts.sans, color: c.text, paddingVertical: 10, ...(Platform.OS === "web" ? { outlineWidth: 0 } : {}) }}
      />
      {value ? (
        <Pressable onPress={() => onChangeText("")} hitSlop={10} accessibilityLabel="Clear search">
          <X size={17} color={c.faint} />
        </Pressable>
      ) : null}
    </View>
  );
}

export function Field({ label, hint, children, style }: { label: string; hint?: ReactNode; children: ReactNode; style?: StyleProp<ViewStyle> }) {
  return (
    <View style={[{ marginBottom: 14 }, style]}>
      <T v="label" tone="muted" style={{ marginBottom: 6 }}>
        {label}
      </T>
      {children}
      {hint ? (
        typeof hint === "string" ? (
          <T v="caption" tone="faint" style={{ marginTop: 5 }}>
            {hint}
          </T>
        ) : (
          hint
        )
      ) : null}
    </View>
  );
}

export function Toggle({ value, onValueChange, disabled }: { value: boolean; onValueChange: (v: boolean) => void; disabled?: boolean }) {
  const { c } = useTheme();
  return (
    <Switch
      value={value}
      disabled={disabled}
      onValueChange={(v) => {
        haptic();
        onValueChange(v);
      }}
      trackColor={{ false: c.surface3, true: c.accent }}
      thumbColor={Platform.OS === "android" ? (value ? c.accentInk : "#f4f4f5") : undefined}
      ios_backgroundColor={c.surface3}
    />
  );
}

/** Label + toggle row. */
export function ToggleRow({ title, subtitle, value, onValueChange }: { title: string; subtitle?: string; value: boolean; onValueChange: (v: boolean) => void }) {
  return <Row title={title} subtitle={subtitle} trailing={<Toggle value={value} onValueChange={onValueChange} />} />;
}

export function Segmented<V extends string>({ options, value, onChange, style }: { options: { value: V; label: string }[]; value: V; onChange: (v: V) => void; style?: StyleProp<ViewStyle> }) {
  const { c } = useTheme();
  return (
    <View style={[{ flexDirection: "row", backgroundColor: c.surface2, borderRadius: 12, padding: 3, borderWidth: StyleSheet.hairlineWidth, borderColor: c.border }, style]}>
      {options.map((o) => {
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
            style={{ flex: 1, paddingVertical: 8, paddingHorizontal: 6, borderRadius: 9, alignItems: "center", backgroundColor: on ? c.surface : "transparent", ...(on && Platform.OS === "ios" ? { shadowColor: "#000", shadowOpacity: 0.06, shadowRadius: 3, shadowOffset: { width: 0, height: 1 } } : {}) }}
          >
            <Text numberOfLines={1} style={{ fontFamily: on ? fonts.semibold : fonts.medium, fontSize: 13, color: on ? c.text : c.muted }}>
              {o.label}
            </Text>
          </Pressable>
        );
      })}
    </View>
  );
}

export function Chip({ label, selected, onPress, color, icon: Icon }: { label: string; selected?: boolean; onPress?: () => void; color?: string | null; icon?: LucideIcon }) {
  const { c } = useTheme();
  const tint = color ?? c.accent;
  return (
    <Pressable
      onPress={() => {
        haptic();
        onPress?.();
      }}
      style={{
        flexDirection: "row",
        alignItems: "center",
        gap: 6,
        paddingHorizontal: 12,
        height: 34,
        borderRadius: 17,
        borderWidth: 1,
        borderColor: selected ? tint : c.border,
        backgroundColor: selected ? alpha(tint, 0.14) : c.surface,
      }}
    >
      {Icon && <Icon size={14} color={selected ? tint : c.muted} />}
      <Text style={{ fontFamily: fonts.medium, fontSize: 13, color: selected ? (color ? c.text : c.accent) : c.muted }}>{label}</Text>
    </Pressable>
  );
}

/** Pick one value from a list, in a bottom sheet with search. */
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
  const [open, setOpen] = useState(false);
  const current = options.find((o) => o.value === value);
  return (
    <>
      <Pressable onPress={() => setOpen(true)} style={[inputStyle(c), { flexDirection: "row", alignItems: "center", gap: 8 }]}>
        {current?.leading}
        <Text numberOfLines={1} style={{ flex: 1, fontFamily: fonts.sans, fontSize: 15, color: current ? c.text : c.faint }}>
          {current?.label ?? (allowNone && value == null ? noneLabel : placeholder)}
        </Text>
        <ChevronDown size={18} color={c.faint} />
      </Pressable>
      <PickerSheet
        open={open}
        onClose={() => setOpen(false)}
        title={title ?? placeholder}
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
        renderItem={({ item }) => (
          <Pressable
            onPress={() => {
              haptic();
              if (!multi) setQ("");
              onPick(item.value);
            }}
            android_ripple={{ color: c.surface3 }}
            style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 20, paddingVertical: 12, minHeight: 50 }}
          >
            {item.leading}
            <View style={{ flex: 1 }}>
              <T weight={isOn(item.value) ? "semibold" : undefined} numberOfLines={1}>
                {item.label}
              </T>
              {item.hint && (
                <T v="caption" tone="muted" numberOfLines={1}>
                  {item.hint}
                </T>
              )}
            </View>
            {isOn(item.value) ? <Check size={18} color={c.accent} /> : multi ? <Circle size={18} color={c.border} /> : null}
          </Pressable>
        )}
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
  const [open, setOpen] = useState(false);
  if (Platform.OS === "web") {
    return <Input value={value ?? ""} onChangeText={(t) => onChange(t || null)} placeholder="YYYY-MM-DD" />;
  }
  const d = value ? new Date(`${value}T12:00:00`) : new Date();
  return (
    <>
      <Pressable onPress={() => setOpen(true)} style={[inputStyle(c), { flexDirection: "row", alignItems: "center" }]}>
        <Text style={{ flex: 1, fontFamily: fonts.sans, fontSize: 15, color: value ? c.text : c.faint }}>{value ? fmtDate(value, "long") : placeholder}</Text>
        {clearable && value ? (
          <Pressable onPress={() => onChange(null)} hitSlop={10}>
            <X size={17} color={c.faint} />
          </Pressable>
        ) : null}
      </Pressable>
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
      {Platform.OS === "ios" && (
        <Sheet open={open} onClose={() => setOpen(false)} title="Date">
          <View style={{ alignItems: "center", paddingBottom: 16 }}>
            <DateTimePicker value={d} mode="date" display="inline" accentColor={c.accent} themeVariant={dark ? "dark" : "light"} onChange={(_, picked) => picked && onChange(todayIso(picked))} />
            <Button title="Done" variant="primary" onPress={() => setOpen(false)} style={{ alignSelf: "stretch", marginHorizontal: 16 }} />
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
  const t: Tone = tone ?? (colored && n > 0 ? "pos" : "text");
  return (
    <T v={v} tone={t} weight={weight} num numberOfLines={1} style={style}>
      {money(value, currency, { sign: signed, compact })}
    </T>
  );
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "accent" | "pos" | "neg" | "warn" }) {
  const { c } = useTheme();
  const map = {
    neutral: [c.surface2, c.muted],
    accent: [c.accentSoft, c.accent],
    pos: [alpha(c.pos, 0.12), c.pos],
    neg: [alpha(c.neg, 0.12), c.neg],
    warn: [alpha(c.warn, 0.15), c.warn],
  } as const;
  const [bg, fg] = map[tone];
  return (
    <View style={{ backgroundColor: bg, borderRadius: 999, paddingHorizontal: 8, paddingVertical: 2, alignSelf: "flex-start" }}>
      <Text style={{ color: fg, fontFamily: fonts.medium, fontSize: 11 }}>{children}</Text>
    </View>
  );
}

export function Progress({ value, color, height = 8 }: { value: number; color?: string | null; height?: number }) {
  const { c } = useTheme();
  const v = Math.max(0, Math.min(100, value || 0));
  const [anim] = useState(() => new Animated.Value(0));
  useEffect(() => {
    Animated.timing(anim, { toValue: v, duration: 700, useNativeDriver: false }).start();
  }, [v, anim]);
  const bg = value > 100 ? c.neg : value > 85 ? c.warn : (color ?? c.accent);
  return (
    <View style={{ height, borderRadius: height, backgroundColor: c.surface3, overflow: "hidden" }}>
      <Animated.View style={{ height, borderRadius: height, backgroundColor: bg, width: anim.interpolate({ inputRange: [0, 100], outputRange: ["0%", "100%"] }) }} />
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

export function CategoryDot({ icon, color, size = "md" }: { icon?: string | null; color?: string | null; size?: "sm" | "md" | "lg" }) {
  const Icon = (icon && ICONS[icon]) || Circle;
  const col = color ?? "#8d94a2";
  const box = size === "sm" ? 28 : size === "md" ? 38 : 46;
  return (
    <View style={{ width: box, height: box, borderRadius: box / 3, backgroundColor: alpha(col, 0.14), alignItems: "center", justifyContent: "center" }}>
      <Icon size={size === "sm" ? 14 : 19} color={col} strokeWidth={2} />
    </View>
  );
}

export function Initials({ name, color, size = 38 }: { name: string; color?: string | null; size?: number }) {
  const { c } = useTheme();
  return (
    <View style={{ width: size, height: size, borderRadius: size / 3, backgroundColor: color ? alpha(color, 0.14) : c.surface3, alignItems: "center", justifyContent: "center" }}>
      <Text style={{ fontFamily: fonts.semibold, fontSize: size * 0.32, color: color ?? c.muted }}>{initials(name)}</Text>
    </View>
  );
}

export function Dot({ color, size = 10 }: { color?: string | null; size?: number }) {
  const { c } = useTheme();
  return <View style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: color ?? c.faint }} />;
}

export function Skeleton({ height = 16, width, radius = 10, style }: { height?: number; width?: ViewStyle["width"]; radius?: number; style?: StyleProp<ViewStyle> }) {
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
  return <Animated.View style={[{ height, width, borderRadius: radius, backgroundColor: c.surface2, opacity: pulse }, style]} />;
}

/** Placeholder list while a screen loads. */
export function LoadingList({ rows = 6 }: { rows?: number }) {
  return (
    <View style={{ gap: 10 }}>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} height={58} radius={16} />
      ))}
    </View>
  );
}

export function Empty({ icon: Icon, title, children, action }: { icon: LucideIcon; title: string; children?: ReactNode; action?: ReactNode }) {
  const { c } = useTheme();
  return (
    <View style={{ alignItems: "center", paddingHorizontal: 24, paddingVertical: 48 }}>
      <View style={{ width: 52, height: 52, borderRadius: 18, backgroundColor: c.accentSoft, alignItems: "center", justifyContent: "center", marginBottom: 14 }}>
        <Icon size={24} color={c.accent} />
      </View>
      <T v="title" center>
        {title}
      </T>
      {children ? (
        <T v="small" tone="muted" center style={{ marginTop: 6, maxWidth: 320 }}>
          {children}
        </T>
      ) : null}
      {action && <View style={{ marginTop: 18 }}>{action}</View>}
    </View>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  const { c } = useTheme();
  if (!error) return null;
  return (
    <View style={{ backgroundColor: alpha(c.neg, 0.1), borderRadius: 12, paddingHorizontal: 12, paddingVertical: 10, marginVertical: 8 }}>
      <T v="small" tone="neg">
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
      <View style={{ width: 52, height: 52, borderRadius: 18, backgroundColor: alpha(c.neg, 0.12), alignItems: "center", justifyContent: "center", marginBottom: 14 }}>
        <X size={24} color={c.neg} />
      </View>
      <T v="title" center>
        Couldn't load this
      </T>
      <T v="small" tone="muted" center style={{ marginTop: 6, maxWidth: 320 }}>
        {error instanceof Error ? error.message : String(error)}
      </T>
      {onRetry && <Button title="Try again" onPress={onRetry} style={{ marginTop: 18 }} />}
    </View>
  );
}

// --- overlays ------------------------------------------------------------------------------

/** Bottom sheet on a transparent modal: backdrop tap or the close button dismisses it. */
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
      <KeyboardAvoidingView behavior={Platform.OS === "ios" ? "padding" : "height"} style={{ flex: 1 }}>
        <Pressable style={[StyleSheet.absoluteFill, { backgroundColor: c.overlay }]} onPress={onClose} accessibilityLabel="Close" />
        <View style={{ flex: 1 }} pointerEvents="box-none" />
        <View
          style={{
            backgroundColor: c.surface,
            borderTopLeftRadius: 28,
            borderTopRightRadius: 28,
            maxHeight: "92%",
            ...(fill ? { height: "88%" } : {}),
            paddingBottom: Math.max(insets.bottom, 12),
          }}
        >
          <View style={{ alignItems: "center", paddingTop: 8 }}>
            <View style={{ width: 40, height: 5, borderRadius: 3, backgroundColor: c.surface3 }} />
          </View>
          {title !== undefined && (
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8, paddingLeft: 20, paddingRight: 10, paddingTop: 6, paddingBottom: 8 }}>
              <View style={{ flex: 1 }}>{typeof title === "string" ? <T v="heading">{title}</T> : title}</View>
              <IconButton icon={X} label="Close" onPress={onClose} />
            </View>
          )}
          {children}
          {footer}
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** Scrollable body for a Sheet holding a form. */
export function SheetBody({ children }: { children: ReactNode }) {
  return (
    <ScrollView style={{ flexGrow: 0 }} contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 16 }} keyboardShouldPersistTaps="handled">
      {children}
    </ScrollView>
  );
}

/** Colour swatches. */
export function ColorPicker({ value, onChange, colors }: { value: string | null | undefined; onChange: (c: string) => void; colors: string[] }) {
  const { c } = useTheme();
  return (
    <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
      {colors.map((col) => (
        <Pressable
          key={col}
          accessibilityLabel={col}
          onPress={() => {
            haptic();
            onChange(col);
          }}
          style={{ width: 32, height: 32, borderRadius: 16, backgroundColor: col, borderWidth: value === col ? 3 : 0, borderColor: c.text }}
        />
      ))}
    </View>
  );
}

export { ICONS };
