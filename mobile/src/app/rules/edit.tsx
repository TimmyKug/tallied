import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { router, Stack, useLocalSearchParams } from "expo-router";
import { Eye, Play, Plus, Trash2, X } from "lucide-react-native";
import { useEffect, useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import { useToast } from "@/components/toast";
import { Button, Card, ErrorNote, Field, Input, Segmented, Select, T, ToggleRow } from "@/components/ui";
import { del, get, post, put } from "@/lib/api";
import { confirm } from "@/lib/confirm";
import { categoryIndex, useAccounts, useCategories, useLedgerRefresh, useRuleSuggestions } from "@/lib/queries";
import { ACTIONS, blankRule, type Draft, FIELDS, isNum, NO_ACTION_VALUE, NO_VALUE, NUM_OPS, TEXT_OPS } from "@/lib/rules";
import { useTheme } from "@/lib/theme";
import type { Rule } from "@/lib/types";

type Change = { transaction_id: number; description?: string; changes: Record<string, unknown> };

const opts = (m: Record<string, string>) => Object.entries(m).map(([value, label]) => ({ value, label }));

export default function RuleEditor() {
  const { c } = useTheme();
  const { id, from, suggestion } = useLocalSearchParams<{ id?: string; from?: string; suggestion?: string }>();
  const suggestions = useRuleSuggestions();
  const qc = useQueryClient();
  const rules = useQuery({ queryKey: ["rules"], queryFn: () => get<Rule[]>("/rules"), enabled: !!id });
  const [d, setD] = useState<Draft | null>(id || from || suggestion ? null : blankRule());
  const [preview, setPreview] = useState<Change[] | null>(null);
  const { data: cats } = useCategories();
  const idx = categoryIndex(cats);
  const { data: accounts } = useAccounts();
  const refresh = useLedgerRefresh();
  const toast = useToast();

  // Editing an existing rule: take it from the list once loaded.
  const existing = id ? rules.data?.find((r) => r.id === Number(id)) : undefined;
  if (existing && !d) setD({ ...existing });
  // "Review rule" on a suggestion.
  if (suggestion && !d && (suggestions.data || suggestions.error)) setD({ ...blankRule(), ...suggestions.data?.find((s) => s.account_id === Number(suggestion))?.rule });
  // "Make a rule" from a transaction: the server suggests one.
  useEffect(() => {
    if (!from) return;
    post<Draft>(`/rules/from-transaction/${from}`)
      .then((x) => setD({ ...blankRule(), ...x }))
      .catch(() => setD(blankRule()));
  }, [from]);

  const body = () => (d ? { name: d.name.trim() || "Untitled rule", strict: d.strict, stop_processing: d.stop_processing, active: d.active, triggers: d.triggers, actions: d.actions } : null);
  const save = useMutation({
    mutationFn: () => (d?.id ? put<Rule>(`/rules/${d.id}`, body()) : post<Rule>("/rules", body())),
    onSuccess: (r) => {
      refresh();
      qc.invalidateQueries({ queryKey: ["rules"] });
      setD((x) => (x ? { ...x, id: r.id } : x));
    },
  });
  const run = useMutation({
    mutationFn: async (dry: boolean) => {
      const r = await save.mutateAsync();
      return post<Change[]>(`/rules/${r.id}/apply`, { dry_run: dry });
    },
    onSuccess: (res, dry) => {
      if (dry) setPreview(res);
      else {
        refresh();
        toast(`Applied to ${res.length} transaction${res.length === 1 ? "" : "s"}`);
        router.back();
      }
    },
  });
  const remove = useMutation({
    mutationFn: () => del(`/rules/${d?.id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["rules"] });
      toast("Rule deleted");
      router.back();
    },
  });

  if (!d) {
    return (
      <View style={{ flex: 1, backgroundColor: c.bg, padding: 20 }}>
        <T tone="muted">Loading…</T>
      </View>
    );
  }

  const setT = (i: number, p: Partial<Rule["triggers"][number]>) => setD({ ...d, triggers: d.triggers.map((t, j) => (j === i ? { ...t, ...p } : t)) });
  const setA = (i: number, p: Partial<Rule["actions"][number]>) => setD({ ...d, actions: d.actions.map((t, j) => (j === i ? { ...t, ...p } : t)) });

  return (
    <>
      <Stack.Screen options={{ title: d.id ? "Edit rule" : "New rule" }} />
      <ScrollView style={{ flex: 1, backgroundColor: c.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
        <Field label="Name">
          <Input value={d.name} onChangeText={(name) => setD({ ...d, name })} placeholder="Streaming services" />
        </Field>

        <View style={{ flexDirection: "row", alignItems: "center", gap: 10, marginBottom: 8 }}>
          <T v="label" tone="muted">
            When
          </T>
          <Segmented
            value={d.strict ? "all" : "any"}
            onChange={(v) => setD({ ...d, strict: v === "all" })}
            options={[
              { value: "all", label: "all" },
              { value: "any", label: "any" },
            ]}
            style={{ width: 120 }}
          />
          <T v="label" tone="muted">
            of these match
          </T>
        </View>
        <View style={{ gap: 10 }}>
          {d.triggers.map((t, i) => {
            const ops = isNum(t.field) ? NUM_OPS : TEXT_OPS;
            return (
              <Card key={i} style={{ padding: 12, gap: 8 }}>
                <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
                  <View style={{ flex: 1 }}>
                    <Select value={t.field} options={opts(FIELDS)} onChange={(field) => field && setT(i, { field, op: isNum(field) ? "gt" : "contains" })} title="Field" />
                  </View>
                  {d.triggers.length > 1 && (
                    <Pressable accessibilityLabel="Remove condition" hitSlop={8} onPress={() => setD({ ...d, triggers: d.triggers.filter((_, j) => j !== i) })}>
                      <X size={18} color={c.faint} />
                    </Pressable>
                  )}
                </View>
                <Select value={t.op} options={opts(ops)} onChange={(op) => op && setT(i, { op })} title="Condition" />
                {!NO_VALUE.has(t.op) && (
                  <Input
                    value={String(Array.isArray(t.value) ? t.value.join("-") : (t.value ?? ""))}
                    onChangeText={(v) => setT(i, { value: t.op === "between" ? v.split(/[-–]/).map((x) => x.trim()) : v })}
                    placeholder={t.op === "between" ? "10-20" : isNum(t.field) ? "0" : "text"}
                    keyboardType={isNum(t.field) ? "numbers-and-punctuation" : "default"}
                    autoCapitalize="none"
                  />
                )}
              </Card>
            );
          })}
          <Button title="Add condition" size="sm" variant="ghost" icon={Plus} style={{ alignSelf: "flex-start" }} onPress={() => setD({ ...d, triggers: [...d.triggers, { field: "description", op: "contains", value: "" }] })} />
        </View>

        <T v="label" tone="muted" style={{ marginTop: 16, marginBottom: 8 }}>
          Then
        </T>
        <View style={{ gap: 10 }}>
          {d.actions.map((a, i) => (
            <Card key={i} style={{ padding: 12, gap: 8 }}>
              <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
                <View style={{ flex: 1 }}>
                  <Select value={a.type} options={opts(ACTIONS)} onChange={(type) => type && setA(i, { type, value: "" })} title="Action" />
                </View>
                {d.actions.length > 1 && (
                  <Pressable accessibilityLabel="Remove action" hitSlop={8} onPress={() => setD({ ...d, actions: d.actions.filter((_, j) => j !== i) })}>
                    <X size={18} color={c.faint} />
                  </Pressable>
                )}
              </View>
              {a.type === "set_category" ? (
                <Select
                  value={String(a.value ?? "") || null}
                  options={idx.sorted.map((x) => ({ value: idx.fullName(x), label: idx.fullName(x) }))}
                  onChange={(value) => setA(i, { value: value ?? "" })}
                  placeholder="Choose a category…"
                  title="Category"
                  searchable
                />
              ) : a.type === "transfer_to_account" ? (
                <Select
                  value={String(a.value ?? "") || null}
                  options={(accounts ?? []).map((x) => ({ value: String(x.id), label: x.name }))}
                  onChange={(value) => setA(i, { value: value ?? "" })}
                  placeholder="Choose your account…"
                  title="Account"
                />
              ) : !NO_ACTION_VALUE.has(a.type) ? (
                <Input value={String(a.value ?? "")} onChangeText={(value) => setA(i, { value })} />
              ) : null}
            </Card>
          ))}
          <Button title="Add action" size="sm" variant="ghost" icon={Plus} style={{ alignSelf: "flex-start" }} onPress={() => setD({ ...d, actions: [...d.actions, { type: "add_tag", value: "" }] })} />
        </View>

        <Card style={{ marginTop: 16 }}>
          <ToggleRow title="Active" value={d.active} onValueChange={(active) => setD({ ...d, active })} />
          <ToggleRow title="Stop other rules after this one" value={d.stop_processing} onValueChange={(stop_processing) => setD({ ...d, stop_processing })} />
        </Card>

        {preview && (
          <Card style={{ marginTop: 16, padding: 14 }}>
            <T weight="medium">{preview.length ? `Would change ${preview.length} transaction${preview.length === 1 ? "" : "s"}` : "Matches nothing that would change."}</T>
            {preview.slice(0, 30).map((p) => (
              <T key={p.transaction_id} v="caption" tone="muted" numberOfLines={1} style={{ marginTop: 4 }}>
                {p.description || `#${p.transaction_id}`} →{" "}
                {Object.entries(p.changes)
                  .map(([k, v]) => `${k.replaceAll("_", " ")}: ${Array.isArray(v) ? v.join(", ") : v}`)
                  .join("; ")}
              </T>
            ))}
            <T v="caption" tone="faint" style={{ marginTop: 8 }}>
              Fields you edited by hand are never changed.
            </T>
          </Card>
        )}

        <ErrorNote error={save.error || run.error || remove.error} />
        <View style={{ gap: 10, marginTop: 16 }}>
          <Button
            title="Save"
            variant="primary"
            size="lg"
            loading={save.isPending && !run.isPending}
            onPress={() =>
              save.mutate(undefined, {
                onSuccess: () => {
                  toast("Rule saved");
                  router.back();
                },
              })
            }
          />
          <View style={{ flexDirection: "row", gap: 10 }}>
            <Button title="Preview" icon={Eye} flex loading={run.isPending && run.variables === true} onPress={() => run.mutate(true)} />
            <Button title="Save & apply" icon={Play} flex loading={run.isPending && run.variables === false} onPress={() => run.mutate(false)} />
          </View>
          {d.id && (
            <Button
              title="Delete rule"
              icon={Trash2}
              variant="danger"
              onPress={async () => {
                if (await confirm("Delete this rule?")) remove.mutate();
              }}
            />
          )}
        </View>
      </ScrollView>
    </>
  );
}
