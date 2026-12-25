import { useMutation, useQuery } from "@tanstack/react-query";
import { router, Stack, useLocalSearchParams } from "expo-router";
import { GitMerge, Pencil } from "lucide-react-native";
import { useState } from "react";
import { View } from "react-native";
import { CategoryPicker } from "@/components/CategoryPicker";
import { useToast } from "@/components/toast";
import { TxList } from "@/components/TxList";
import { Button, Card, CategoryDot, ErrorNote, Field, IconButton, Initials, Input, Money, PickerSheet, Row, Sheet, SheetBody, Skeleton, T } from "@/components/ui";
import { get, patch, post } from "@/lib/api";
import { confirm } from "@/lib/confirm";
import { categoryIndex, useCategories, useLedgerRefresh } from "@/lib/queries";
import type { Account, TxPage } from "@/lib/types";

/** A payee (or payer): its transactions, default category, other names, and merging. */
export default function PayeeScreen() {
  const id = Number(useLocalSearchParams<{ id: string }>().id);
  const q = useQuery({ queryKey: ["account", id], queryFn: () => get<Account>(`/accounts/${id}`) });
  const a = q.data;
  const { data: cats } = useCategories();
  const idx = categoryIndex(cats);
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const [totals, setTotals] = useState<TxPage | null>(null);
  const [picking, setPicking] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [merging, setMerging] = useState(false);
  const others = useQuery({
    queryKey: ["accounts", "type", a?.type],
    queryFn: () => get<Account[]>("/accounts", { type: a!.type, include_inactive: true }),
    enabled: merging && !!a,
  });
  const fail = (e: unknown) => toast((e as Error).message, { tone: "neg" });
  const save = useMutation({
    mutationFn: (body: Record<string, unknown>) => patch(`/accounts/${id}`, body),
    onSuccess: () => {
      refresh();
      toast("Saved");
    },
    onError: fail,
  });
  const merge = useMutation({
    mutationFn: (target: number) => post<Account>(`/accounts/${id}/merge-into/${target}`),
    onSuccess: (t) => {
      refresh();
      toast(`Merged into ${t.name}`);
      router.replace(`/payees/${t.id}`);
    },
    onError: fail,
  });
  const cat = a?.default_category_id ? idx.byId.get(a.default_category_id) : undefined;
  const top = cat ? idx.top(cat) : undefined;

  const header = !a ? (
    <Skeleton height={120} />
  ) : (
    <View>
      <View style={{ alignItems: "center", paddingVertical: 8 }}>
        <Initials name={a.name} size={56} />
        <T v="heading" center style={{ marginTop: 10 }}>
          {a.name}
        </T>
        <T v="small" tone="muted">
          {a.type === "revenue" ? "Pays you" : "You pay them"}
          {totals ? ` · ${totals.total} transactions` : ""}
        </T>
        {totals && <Money value={a.type === "revenue" ? totals.sum_in : totals.sum_out} currency={totals.currency} v="display" style={{ marginTop: 6 }} />}
      </View>
      <Card style={{ marginTop: 12 }}>
        <Row
          title="Default category"
          subtitle="New payments to this payee get it"
          leading={cat ? <CategoryDot size="sm" icon={cat.icon ?? top?.icon} color={cat.color ?? top?.color} /> : undefined}
          trailing={
            <T v="small" tone={cat ? "text" : "faint"} numberOfLines={1} style={{ maxWidth: 130 }}>
              {cat ? cat.name : "None"}
            </T>
          }
          chevron
          onPress={() => setPicking(true)}
        />
        <Row title="Merge into another payee" subtitle={'e.g. "REWE 1234" into "REWE"'} icon={GitMerge} chevron onPress={() => setMerging(true)} />
      </Card>
      {a.aliases.length > 0 && (
        <T v="caption" tone="faint" style={{ marginTop: 8, paddingHorizontal: 4 }}>
          Also known as: {a.aliases.join(", ")}
        </T>
      )}
      <T v="overline" tone="faint" style={{ marginTop: 22, marginBottom: -4, paddingHorizontal: 4 }}>
        Transactions
      </T>
    </View>
  );

  return (
    <>
      <Stack.Screen options={{ title: "", headerRight: () => (a ? <IconButton icon={Pencil} label="Rename" onPress={() => setRenaming(true)} /> : null) }} />
      <TxList q="" params={{ account_id: id }} header={header} onTotals={setTotals} />
      <CategoryPicker open={picking} onClose={() => setPicking(false)} value={a?.default_category_id ?? null} allowCreate={false} onPick={(p) => save.mutate({ default_category_id: p?.id ?? null })} />
      {a && renaming && <Rename account={a} onClose={() => setRenaming(false)} />}
      <PickerSheet
        open={merging}
        onClose={() => setMerging(false)}
        title="Merge into…"
        searchable
        value={null}
        options={(others.data ?? []).filter((o) => o.id !== id).map((o) => ({ value: o.id, label: o.name }))}
        onPick={async (target) => {
          setMerging(false);
          const name = others.data?.find((o) => o.id === target)?.name;
          if (await confirm(`Merge “${a?.name}” into “${name}”?`, "Its transactions move over and its name becomes an alias, so future imports land there too.", "Merge", false)) merge.mutate(target);
        }}
      />
    </>
  );
}

function Rename({ account, onClose }: { account: Account; onClose: () => void }) {
  const [name, setName] = useState(account.name);
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () => patch(`/accounts/${account.id}`, { name: name.trim() }),
    onSuccess: () => {
      refresh();
      toast("Renamed");
      onClose();
    },
  });
  return (
    <Sheet open onClose={onClose} title="Rename payee">
      <SheetBody>
        <Field label="Name">
          <Input autoFocus value={name} onChangeText={setName} />
        </Field>
        <ErrorNote error={save.error} />
        <Button title="Save" variant="primary" size="lg" loading={save.isPending} disabled={!name.trim()} onPress={() => save.mutate()} />
      </SheetBody>
    </Sheet>
  );
}
