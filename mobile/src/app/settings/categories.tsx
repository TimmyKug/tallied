import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Stack } from "expo-router";
import { Plus, Tag as TagIcon, Trash2, X } from "lucide-react-native";
import { useState } from "react";
import { Pressable, View } from "react-native";
import { useToast } from "@/components/toast";
import { Button, Card, CategoryDot, ColorPicker, Divider, ErrorNote, Field, ICON_NAMES, ICONS, Input, Row, Screen, SectionLabel, Segmented, Select, Sheet, SheetBody, T } from "@/components/ui";
import { del, patch, post } from "@/lib/api";
import { confirm } from "@/lib/confirm";
import { categoryIndex, useCategories, useLedgerRefresh, useTags } from "@/lib/queries";
import { alpha, PALETTE, useTheme } from "@/lib/theme";
import type { Category } from "@/lib/types";

type Kind = "expense" | "income" | "transfer";

export default function Categories() {
  const { c } = useTheme();
  const { data: cats } = useCategories();
  const { data: tags } = useTags();
  const [kind, setKind] = useState<Kind>("expense");
  const [editing, setEditing] = useState<Partial<Category> | null>(null);
  const [newTag, setNewTag] = useState("");
  const qc = useQueryClient();
  const toast = useToast();
  const idx = categoryIndex(cats);
  const tops = idx.sorted.filter((x) => !x.parent_id && (x.kind ?? "expense") === kind);
  const children = (id: number) => idx.sorted.filter((x) => x.parent_id === id);

  const addTag = useMutation({
    mutationFn: () => post("/tags", { name: newTag.trim() }),
    onSuccess: () => {
      setNewTag("");
      qc.invalidateQueries({ queryKey: ["tags"] });
    },
    onError: (e) => toast((e as Error).message, { tone: "neg" }),
  });
  const removeTag = useMutation({
    mutationFn: (id: number) => del(`/tags/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tags"] }),
  });

  return (
    <>
      <Stack.Screen options={{ title: "" }} />
      <Screen title="Categories" subtitle="Tap one to rename it, recolour it or move it under another.">
        <Segmented<Kind>
          value={kind}
          onChange={setKind}
          options={[
            { value: "expense", label: "Spending" },
            { value: "income", label: "Income" },
            { value: "transfer", label: "Transfers" },
          ]}
        />
        <Card style={{ marginTop: 14 }}>
          {tops.length === 0 && (
            <T v="small" tone="muted" style={{ padding: 18 }}>
              No categories of this kind.
            </T>
          )}
          {tops.map((t, i) => (
            <View key={t.id}>
              {i > 0 && <Divider inset={64} />}
              <Row leading={<CategoryDot icon={t.icon} color={t.color} />} title={t.name} onPress={() => setEditing(t)} chevron />
              {children(t.id).map((ch) => (
                <View key={ch.id} style={{ paddingLeft: 28 }}>
                  <Row leading={<CategoryDot icon={ch.icon} color={ch.color ?? t.color} size="sm" />} title={ch.name} onPress={() => setEditing(ch)} chevron />
                </View>
              ))}
            </View>
          ))}
        </Card>
        <Button title="New category" icon={Plus} variant="ghost" style={{ alignSelf: "flex-start", marginTop: 8 }} onPress={() => setEditing({ name: "", kind, color: PALETTE[0], icon: null, parent_id: null })} />

        <SectionLabel>Tags</SectionLabel>
        <Card style={{ padding: 16 }}>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
            {(tags ?? []).map((t) => (
              <View key={t.id} style={{ flexDirection: "row", alignItems: "center", gap: 6, paddingLeft: 10, paddingRight: 6, height: 32, borderRadius: 16, backgroundColor: alpha(t.color ?? c.accent, 0.12) }}>
                <TagIcon size={13} color={t.color ?? c.accent} />
                <T v="small">{t.name}</T>
                <Pressable
                  accessibilityLabel={`Delete tag ${t.name}`}
                  hitSlop={8}
                  onPress={async () => {
                    if (await confirm(`Delete the tag “${t.name}”?`, "It's removed from every transaction.")) removeTag.mutate(t.id);
                  }}
                >
                  <X size={14} color={c.faint} />
                </Pressable>
              </View>
            ))}
            {!tags?.length && (
              <T v="small" tone="muted">
                No tags yet.
              </T>
            )}
          </View>
          <View style={{ flexDirection: "row", gap: 8, marginTop: 14 }}>
            <View style={{ flex: 1 }}>
              <Input value={newTag} onChangeText={setNewTag} placeholder="New tag" autoCapitalize="none" onSubmitEditing={() => newTag.trim() && addTag.mutate()} />
            </View>
            <Button title="Add" disabled={!newTag.trim()} loading={addTag.isPending} onPress={() => addTag.mutate()} />
          </View>
        </Card>
      </Screen>
      <CategoryEditor value={editing} onClose={() => setEditing(null)} parents={idx.sorted.filter((x) => !x.parent_id && x.id !== editing?.id)} />
    </>
  );
}

function CategoryEditor({ value, onClose, parents }: { value: Partial<Category> | null; onClose: () => void; parents: Category[] }) {
  const [f, setF] = useState<Partial<Category> | null>(value);
  const [shown, setShown] = useState(value);
  if (value !== shown) {
    setShown(value);
    setF(value);
  }
  const refresh = useLedgerRefresh();
  const qc = useQueryClient();
  const done = () => {
    qc.invalidateQueries({ queryKey: ["categories"] });
    refresh();
    onClose();
  };
  const save = useMutation({
    mutationFn: () => {
      const body = { name: f?.name?.trim(), color: f?.color ?? null, icon: f?.icon ?? null, parent_id: f?.parent_id ?? null, kind: f?.kind ?? "expense" };
      return f?.id ? patch(`/categories/${f.id}`, body) : post("/categories", body);
    },
    onSuccess: done,
  });
  const remove = useMutation({ mutationFn: () => del(`/categories/${f?.id}`), onSuccess: done });
  const { c } = useTheme();
  return (
    <Sheet open={!!value} onClose={onClose} title={f?.id ? "Edit category" : "New category"} fill>
      {f && (
        <SheetBody>
          <Field label="Name">
            <Input value={f.name ?? ""} onChangeText={(name) => setF({ ...f, name })} />
          </Field>
          <Field label="Inside">
            <Select
              value={f.parent_id ? String(f.parent_id) : ""}
              options={[{ value: "", label: "Nothing (top level)" }, ...parents.filter((p) => p.kind === f.kind).map((p) => ({ value: String(p.id), label: p.name }))]}
              onChange={(v) => setF({ ...f, parent_id: v ? Number(v) : null })}
              title="Parent category"
            />
          </Field>
          <Field label="Colour">
            <ColorPicker value={f.color} onChange={(color) => setF({ ...f, color })} colors={PALETTE} />
          </Field>
          <Field label="Icon">
            <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
              {ICON_NAMES.map((name) => {
                const Icon = ICONS[name];
                const on = f.icon === name;
                return (
                  <Pressable
                    key={name}
                    accessibilityLabel={name}
                    onPress={() => setF({ ...f, icon: name })}
                    style={{ width: 40, height: 40, borderRadius: 12, alignItems: "center", justifyContent: "center", backgroundColor: on ? alpha(f.color ?? c.accent, 0.18) : c.surface2, borderWidth: on ? 1.5 : 0, borderColor: f.color ?? c.accent }}
                  >
                    <Icon size={18} color={on ? (f.color ?? c.accent) : c.muted} />
                  </Pressable>
                );
              })}
            </View>
          </Field>
          <ErrorNote error={save.error || remove.error} />
          <Button title="Save" variant="primary" size="lg" loading={save.isPending} disabled={!f.name?.trim()} onPress={() => save.mutate()} />
          {f.id && (
            <Button
              title="Delete category"
              icon={Trash2}
              variant="danger"
              style={{ marginTop: 10 }}
              onPress={async () => {
                if (await confirm(`Delete “${f.name}”?`, "Its transactions become uncategorised.")) remove.mutate();
              }}
            />
          )}
        </SheetBody>
      )}
    </Sheet>
  );
}
