import { useMutation } from "@tanstack/react-query";
import { router } from "expo-router";
import { useState } from "react";
import { ScrollView, View } from "react-native";
import { CategoryPicker, type CategoryPick } from "@/components/CategoryPicker";
import { TagEditor } from "@/components/TagEditor";
import { useToast } from "@/components/toast";
import { Button, Card, CategoryDot, DateField, Dot, ErrorNote, Field, Input, Segmented, Select, T } from "@/components/ui";
import { post } from "@/lib/api";
import { isOwn, parseAmount, todayIso } from "@/lib/format";
import { categoryIndex, useAccounts, useCategories, useLedgerRefresh } from "@/lib/queries";
import { useTheme } from "@/lib/theme";

type Kind = "withdrawal" | "deposit" | "transfer";

export default function NewTransaction() {
  const { c } = useTheme();
  const { data: accounts } = useAccounts();
  const { data: cats } = useCategories();
  // Everyday accounts first: that's where most hand-entered spending comes from.
  const rank = (r: string | null) => (!r || r === "checking" ? 0 : r === "depot" ? 2 : 1);
  const own = (accounts ?? []).filter((a) => isOwn(a.type) && a.active).sort((a, b) => rank(a.role) - rank(b.role));
  const [kind, setKind] = useState<Kind>("withdrawal");
  const [form, setForm] = useState({ date: todayIso(), amount: "", account: null as number | null, other: null as number | null, counterparty: "", description: "", notes: "" });
  const [category, setCategory] = useState<CategoryPick>(null);
  const [tags, setTags] = useState<string[]>([]);
  const [picking, setPicking] = useState(false);
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const account = form.account ?? own[0]?.id ?? null;

  const create = useMutation({
    mutationFn: () => {
      const split: Record<string, unknown> = { date: form.date, amount: parseAmount(form.amount), description: form.description, notes: form.notes, tags };
      if (kind === "withdrawal") Object.assign(split, { source_id: account, destination_name: form.counterparty.trim() || "Cash" });
      if (kind === "deposit") Object.assign(split, { destination_id: account, source_name: form.counterparty.trim() || "Unknown" });
      if (kind === "transfer") Object.assign(split, { source_id: account, destination_id: form.other });
      if (kind !== "transfer" && category) Object.assign(split, category.id ? { category_id: category.id } : { category_name: category.name });
      return post("/transactions", { splits: [split] });
    },
    onSuccess: () => {
      refresh();
      toast("Transaction added");
      router.back();
    },
  });

  const idx = categoryIndex(cats);
  const cat = category?.id ? idx.byId.get(category.id) : undefined;
  const top = cat ? idx.top(cat) : undefined;
  const accountOptions = own.map((a) => ({ value: a.id, label: a.name, leading: <Dot color={a.color} /> }));

  return (
    <ScrollView style={{ flex: 1, backgroundColor: c.bg }} contentContainerStyle={{ padding: 16, paddingBottom: 48 }} keyboardShouldPersistTaps="handled">
      <Segmented
        value={kind}
        onChange={setKind}
        options={[
          { value: "withdrawal", label: "Spending" },
          { value: "deposit", label: "Income" },
          { value: "transfer", label: "Transfer" },
        ]}
        style={{ marginBottom: 18 }}
      />
      <View style={{ alignItems: "center", marginBottom: 18 }}>
        <Input
          value={form.amount}
          onChangeText={(amount) => setForm({ ...form, amount })}
          placeholder="0.00"
          keyboardType="decimal-pad"
          autoFocus
          style={{ fontFamily: "InstrumentSerif_400Regular", fontSize: 52, textAlign: "center", borderWidth: 0, backgroundColor: "transparent", minHeight: 76, color: kind === "deposit" ? c.pos : c.text }}
        />
        <T v="caption" tone="faint">
          {kind === "withdrawal" ? "Money out" : kind === "deposit" ? "Money in" : "Between your accounts"}
        </T>
      </View>
      <Card style={{ padding: 16 }}>
        <Field label="Date">
          <DateField value={form.date} onChange={(d) => d && setForm({ ...form, date: d })} />
        </Field>
        <Field label={kind === "deposit" ? "Into" : "From"}>
          <Select value={account} options={accountOptions} onChange={(v) => setForm({ ...form, account: v })} title="Account" />
        </Field>
        {kind === "transfer" ? (
          <Field label="To">
            <Select value={form.other} options={accountOptions.filter((a) => a.value !== account)} onChange={(v) => setForm({ ...form, other: v })} title="To account" />
          </Field>
        ) : (
          <>
            <Field label={kind === "deposit" ? "From (payer)" : "To (payee)"}>
              <Input value={form.counterparty} onChangeText={(counterparty) => setForm({ ...form, counterparty })} placeholder={kind === "deposit" ? "Employer" : "Shop"} />
            </Field>
            <Field label="Category">
              <Card onPress={() => setPicking(true)} style={{ flexDirection: "row", alignItems: "center", gap: 10, padding: 10, backgroundColor: c.surface2, shadowOpacity: 0, elevation: 0 }}>
                {category ? (
                  <>
                    <CategoryDot size="sm" icon={cat?.icon ?? top?.icon} color={cat?.color ?? top?.color} />
                    <T>{cat ? idx.fullName(cat) : category.name}</T>
                  </>
                ) : (
                  <T tone="faint" style={{ paddingVertical: 4, paddingLeft: 4 }}>
                    Optional: automation will suggest one
                  </T>
                )}
              </Card>
            </Field>
          </>
        )}
        <Field label="Description">
          <Input value={form.description} onChangeText={(description) => setForm({ ...form, description })} />
        </Field>
        <Field label="Tags">
          <TagEditor tags={tags} onChange={setTags} />
        </Field>
        <Field label="Notes" style={{ marginBottom: 0 }}>
          <Input value={form.notes} onChangeText={(notes) => setForm({ ...form, notes })} multiline />
        </Field>
      </Card>
      <ErrorNote error={create.error} />
      <Button
        title="Add transaction"
        variant="primary"
        size="lg"
        style={{ marginTop: 16 }}
        loading={create.isPending}
        disabled={!form.amount || !account || (kind === "transfer" && !form.other)}
        onPress={() => create.mutate()}
      />
      <CategoryPicker open={picking} onClose={() => setPicking(false)} value={category?.id ?? null} onPick={setCategory} />
    </ScrollView>
  );
}
