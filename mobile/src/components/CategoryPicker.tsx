import { Check, Sparkles, X } from "lucide-react-native";
import { useMemo, useState } from "react";
import { FlatList, Pressable, View } from "react-native";
import { categoryIndex, useCategories } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import type { Category } from "@/lib/types";
import { CategoryDot, haptic, SearchInput, Sheet, T } from "./ui";

export type CategoryPick = { id?: number; name?: string } | null;

/** Searchable category list in a sheet. Typing a new "Parent / Child" name offers to create it. */
export function CategoryPicker({
  open,
  onClose,
  value,
  onPick,
  allowNone = true,
  allowCreate = true,
  kind,
}: {
  open: boolean;
  onClose: () => void;
  value: number | null;
  onPick: (c: CategoryPick) => void;
  allowNone?: boolean;
  allowCreate?: boolean;
  kind?: string;
}) {
  const { c } = useTheme();
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const [q, setQ] = useState("");
  const needle = q.trim().toLowerCase();
  const list = idx.sorted.filter((x) => (!kind || x.kind === kind) && (!needle || idx.fullName(x).toLowerCase().includes(needle)));
  const exact = list.some((x) => idx.fullName(x).toLowerCase() === needle || x.name.toLowerCase() === needle);
  const top = (x: Category) => idx.top(x) ?? x;
  const pick = (p: CategoryPick) => {
    haptic();
    setQ("");
    onPick(p);
    onClose();
  };
  return (
    <Sheet
      open={open}
      onClose={() => {
        setQ("");
        onClose();
      }}
      title="Category"
      fill
    >
      <View style={{ paddingHorizontal: 16, paddingBottom: 8 }}>
        <SearchInput value={q} onChangeText={setQ} placeholder="Find or create a category…" />
      </View>
      <FlatList
        data={list}
        keyExtractor={(x) => String(x.id)}
        keyboardShouldPersistTaps="handled"
        ListHeaderComponent={
          <>
            {allowCreate && needle && !exact ? (
              <Pressable onPress={() => pick({ name: q.trim() })} style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 20, paddingVertical: 12 }}>
                <View style={{ width: 28, height: 28, borderRadius: 9, backgroundColor: c.accentSoft, alignItems: "center", justifyContent: "center" }}>
                  <Sparkles size={15} color={c.accent} />
                </View>
                <T tone="accent" weight="medium">
                  Create “{q.trim()}”
                </T>
              </Pressable>
            ) : null}
            {allowNone && value !== null && !needle ? (
              <Pressable onPress={() => pick(null)} style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 20, paddingVertical: 12 }}>
                <View style={{ width: 28, height: 28, borderRadius: 9, backgroundColor: c.surface3, alignItems: "center", justifyContent: "center" }}>
                  <X size={14} color={c.muted} />
                </View>
                <T tone="muted">No category</T>
              </Pressable>
            ) : null}
          </>
        }
        renderItem={({ item }) => (
          <Pressable
            onPress={() => pick({ id: item.id })}
            android_ripple={{ color: c.surface3 }}
            style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 20, paddingVertical: 10, backgroundColor: item.id === value ? c.accentSoft : "transparent" }}
          >
            <CategoryDot size="sm" icon={item.icon ?? top(item).icon} color={item.color ?? top(item).color} />
            <T weight={item.parent_id ? undefined : "medium"} style={{ flex: 1 }} numberOfLines={1}>
              {item.parent_id ? <T tone="faint">{idx.byId.get(item.parent_id)?.name} / </T> : null}
              {item.name}
            </T>
            {item.id === value && <Check size={18} color={c.accent} />}
          </Pressable>
        )}
        contentContainerStyle={{ paddingBottom: 24 }}
      />
    </Sheet>
  );
}
