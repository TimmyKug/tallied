import { X } from "lucide-react-native";
import { useState } from "react";
import { Pressable, TextInput, View } from "react-native";
import { useTags } from "@/lib/queries";
import { fonts, useTheme } from "@/lib/theme";
import { Chip, inputStyle, T } from "./ui";

/** Edit a list of tag names: chips with remove buttons, a text field, and suggestions. */
export function TagEditor({ tags, onChange }: { tags: string[]; onChange: (t: string[]) => void }) {
  const { c } = useTheme();
  const { data: all } = useTags();
  const [draft, setDraft] = useState("");
  const [focused, setFocused] = useState(false);
  const add = (raw = draft) => {
    const t = raw.trim().replace(/^#/, "");
    if (t && !tags.includes(t)) onChange([...tags, t]);
    setDraft("");
  };
  const needle = draft.trim().replace(/^#/, "").toLowerCase();
  const suggestions = (all ?? []).filter((t) => !tags.includes(t.name) && (!needle || t.name.toLowerCase().includes(needle))).slice(0, 8);
  return (
    <View>
      <View style={[inputStyle(c), { flexDirection: "row", flexWrap: "wrap", alignItems: "center", gap: 6, paddingVertical: 8, paddingHorizontal: 10 }, focused && { borderColor: c.accent }]}>
        {tags.map((t) => (
          <View key={t} style={{ flexDirection: "row", alignItems: "center", gap: 4, backgroundColor: c.surface3, borderRadius: 8, paddingLeft: 8, paddingRight: 4, paddingVertical: 3 }}>
            <T v="small">#{t}</T>
            <Pressable accessibilityLabel={`Remove ${t}`} hitSlop={8} onPress={() => onChange(tags.filter((x) => x !== t))}>
              <X size={13} color={c.faint} />
            </Pressable>
          </View>
        ))}
        <TextInput
          value={draft}
          onChangeText={(v) => (v.endsWith(",") || v.endsWith(" ") ? add(v.slice(0, -1)) : setDraft(v))}
          onSubmitEditing={() => add()}
          onFocus={() => setFocused(true)}
          onBlur={() => {
            setFocused(false);
            add();
          }}
          submitBehavior="submit"
          placeholder={tags.length ? "" : "Add tags…"}
          placeholderTextColor={c.faint}
          selectionColor={c.accent}
          autoCapitalize="none"
          autoCorrect={false}
          style={{ flex: 1, minWidth: 80, fontFamily: fonts.sans, fontSize: 15, color: c.text, paddingVertical: 4 }}
        />
      </View>
      {focused && suggestions.length > 0 && (
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 8 }}>
          {suggestions.map((t) => (
            <Chip key={t.id} label={`#${t.name}`} onPress={() => add(t.name)} />
          ))}
        </View>
      )}
    </View>
  );
}
