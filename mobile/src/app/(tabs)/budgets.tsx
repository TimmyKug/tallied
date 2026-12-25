import { useMutation } from "@tanstack/react-query";
import { router, useLocalSearchParams } from "expo-router";
import { PiggyBank, Plus, Target, Trash2 } from "lucide-react-native";
import { useMemo, useState } from "react";
import { Pressable, RefreshControl, ScrollView, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { CurrencyNote } from "@/components/CurrencyNote";
import { useToast } from "@/components/toast";
import {
  Badge,
  Button,
  Card,
  CategoryDot,
  Chip,
  ColorPicker,
  DateField,
  Empty,
  ErrorNote,
  ErrorState,
  Field,
  IconButton,
  Input,
  LoadingList,
  Money,
  PageTitle,
  Progress,
  Segmented,
  Select,
  Sheet,
  SheetBody,
  T,
} from "@/components/ui";
import { del, patch, post, put } from "@/lib/api";
import { ACCOUNT_COLORS } from "@/lib/accounts";
import { confirm } from "@/lib/confirm";
import { useTotal } from "@/lib/currencies";
import { amountInput, date, mainCurrency, money, parseAmount, relDays, toNum } from "@/lib/format";
import { categoryIndex, useBudgets, useCategories, useGoals, useLedgerRefresh } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import type { Budget, BudgetStatus, Category, Goal } from "@/lib/types";

export default function Budgets() {
  const { c } = useTheme();
  const insets = useSafeAreaInsets();
  const params = useLocalSearchParams<{ tab?: string }>();
  const [tab, setTab] = useState<"budgets" | "goals">(params.tab === "goals" ? "goals" : "budgets");
  const [seenParam, setSeenParam] = useState(params.tab);
  if (params.tab !== seenParam) {
    setSeenParam(params.tab);
    if (params.tab === "goals" || params.tab === "budgets") setTab(params.tab);
  }
  const budgets = useBudgets();
  const goals = useGoals();
  const [pulling, setPulling] = useState(false);
  const [editing, setEditing] = useState<Budget | "new" | null>(null);
  const [editingGoal, setEditingGoal] = useState<Goal | "new" | null>(null);
  const available = useTotal((budgets.data ?? []).map((b) => [b.available, b.budget.currency]));
  const spent = useTotal((budgets.data ?? []).map((b) => [b.spent, b.budget.currency]));

  return (
    <View style={{ flex: 1, backgroundColor: c.bg, paddingTop: insets.top }}>
      <ScrollView
        contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: 40 }}
        refreshControl={
          <RefreshControl
            refreshing={pulling}
            onRefresh={async () => {
              setPulling(true);
              await Promise.all([budgets.refetch(), goals.refetch()]).finally(() => setPulling(false));
            }}
            tintColor={c.accent}
            colors={[c.accent]}
            progressBackgroundColor={c.card}
          />
        }
      >
        <PageTitle
          title={tab === "budgets" ? "Budgets" : "Goals"}
          subtitle={
            tab === "budgets" ? (
              budgets.data?.length ? (
                <T v="small" tone="muted" style={{ marginTop: 4 }}>
                  <Money value={spent.sum} v="small" weight="semibold" /> of <Money value={available.sum} v="small" weight="semibold" /> spent this period
                </T>
              ) : (
                "Give every euro a job."
              )
            ) : (
              "Put money aside, see what it takes each month."
            )
          }
          actions={<IconButton icon={Plus} label={tab === "budgets" ? "New budget" : "New goal"} tone="accent" filled onPress={() => (tab === "budgets" ? setEditing("new") : setEditingGoal("new"))} />}
        />
        <Segmented
          value={tab}
          onChange={setTab}
          options={[
            { value: "budgets", label: "Budgets" },
            { value: "goals", label: "Savings goals" },
          ]}
          style={{ marginBottom: 16 }}
        />
        {tab === "budgets" ? (
          budgets.error && !budgets.data ? (
            <ErrorState error={budgets.error} onRetry={() => budgets.refetch()} />
          ) : budgets.isPending ? (
            <LoadingList rows={3} />
          ) : !budgets.data?.length ? (
            <Card>
              <Empty icon={PiggyBank} title="No budgets yet" action={<Button title="Create a budget" variant="primary" onPress={() => setEditing("new")} />}>
                Set a monthly limit for one or more categories. Tallied warns you at 80% and when you go over.
              </Empty>
            </Card>
          ) : (
            <View style={{ gap: 12 }}>
              <CurrencyNote missing={available.missing} />
              {budgets.data.map((b) => (
                <BudgetCard key={b.budget.id} b={b} onEdit={() => setEditing(b.budget)} />
              ))}
            </View>
          )
        ) : goals.error && !goals.data ? (
          <ErrorState error={goals.error} onRetry={() => goals.refetch()} />
        ) : goals.isPending ? (
          <LoadingList rows={3} />
        ) : !goals.data?.length ? (
          <Card>
            <Empty icon={Target} title="No goals yet" action={<Button title="Set a goal" variant="primary" onPress={() => setEditingGoal("new")} />}>
              A holiday, a new laptop, a cushion of three months' rent.
            </Empty>
          </Card>
        ) : (
          <View style={{ gap: 12 }}>
            {goals.data.map((g) => (
              <GoalCard key={g.id} g={g} onEdit={() => setEditingGoal(g)} />
            ))}
          </View>
        )}
      </ScrollView>
      {editing && <BudgetEditor budget={editing} onClose={() => setEditing(null)} />}
      {editingGoal && <GoalEditor goal={editingGoal} onClose={() => setEditingGoal(null)} />}
    </View>
  );
}

function BudgetCard({ b, onEdit }: { b: BudgetStatus; onEdit: () => void }) {
  const { c } = useTheme();
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const names = b.budget.category_ids.map((id) => idx.byId.get(id)).filter((x): x is Category => !!x);
  const remaining = toNum(b.remaining);
  const over = remaining < 0;
  const s = new Date(`${b.period_start}T00:00`).getTime();
  const e = new Date(`${b.period_end}T23:59`).getTime();
  const [now] = useState(() => Date.now());
  const elapsed = Math.min(100, Math.max(0, ((now - s) / (e - s)) * 100));
  const ahead = b.percent > elapsed + 10;
  return (
    <Card onPress={onEdit} style={{ padding: 18 }}>
      <View style={{ flexDirection: "row", alignItems: "flex-start", gap: 10 }}>
        <View style={{ flex: 1 }}>
          <T v="title">{b.budget.name}</T>
          <T v="caption" tone="muted">
            {date(b.period_start)} – {date(b.period_end)}
            {b.budget.auto_budget === "rollover" ? " · rolls over" : ""}
          </T>
        </View>
        {over ? <Badge tone="neg">over by {money(-remaining, b.budget.currency)}</Badge> : ahead ? <Badge tone="warn">spending fast</Badge> : <Badge tone="accent">on track</Badge>}
      </View>
      <View style={{ flexDirection: "row", alignItems: "baseline", marginTop: 14 }}>
        <Money value={b.spent} currency={b.budget.currency} v="display" style={{ flex: 1 }} />
        <T v="small" tone="muted">
          of <Money value={b.available} currency={b.budget.currency} v="small" tone="muted" />
        </T>
      </View>
      <View style={{ marginTop: 10 }}>
        <Progress value={b.percent} color={b.budget.color} height={10} />
        <View accessibilityLabel="Today" style={{ position: "absolute", top: -3, left: `${elapsed}%`, width: 2, height: 16, borderRadius: 1, backgroundColor: c.text, opacity: 0.4 }} />
      </View>
      <T v="caption" tone={over ? "neg" : "muted"} style={{ marginTop: 8 }}>
        {over ? "Over budget." : `${money(remaining, b.budget.currency)} left${b.per_day_left ? ` · ${money(b.per_day_left, b.budget.currency)} a day` : ""}`}
      </T>
      {names.length > 0 && (
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 12 }}>
          {names.map((x) => (
            <Pressable
              key={x.id}
              onPress={() => router.push({ pathname: "/transactions", params: { q: `category:"${x.name}"` } })}
              style={{ flexDirection: "row", alignItems: "center", gap: 6, backgroundColor: c.surface2, borderRadius: 999, paddingLeft: 2, paddingRight: 10, paddingVertical: 2 }}
            >
              <CategoryDot size="sm" icon={x.icon} color={x.color} />
              <T v="caption" tone="muted">
                {x.name}
              </T>
            </Pressable>
          ))}
        </View>
      )}
    </Card>
  );
}

function BudgetEditor({ budget, onClose }: { budget: Budget | "new"; onClose: () => void }) {
  const b = budget === "new" ? null : budget;
  const { data: cats } = useCategories();
  const idx = useMemo(() => categoryIndex(cats), [cats]);
  const expenseCats = idx.sorted.filter((x) => x.kind !== "income");
  const [f, setF] = useState(
    b
      ? { name: b.name, amount: amountInput(b.amount), period: b.period, auto_budget: b.auto_budget, category_ids: b.category_ids, color: b.color ?? ACCOUNT_COLORS[0] }
      : { name: "", amount: "", period: "month", auto_budget: "reset", category_ids: [] as number[], color: ACCOUNT_COLORS[0] },
  );
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () => {
      const body = { ...f, name: f.name.trim(), amount: parseAmount(f.amount) };
      return b ? put(`/budgets/${b.id}`, body) : post("/budgets", body);
    },
    onSuccess: () => {
      refresh();
      toast("Budget saved");
      onClose();
    },
  });
  const remove = useMutation({
    mutationFn: () => del(`/budgets/${b!.id}`),
    onSuccess: () => {
      refresh();
      toast("Budget deleted");
      onClose();
    },
  });
  return (
    <Sheet open onClose={onClose} title={b ? "Edit budget" : "New budget"} fill>
      <SheetBody>
        <Field label="Name">
          <Input autoFocus={!b} value={f.name} onChangeText={(name) => setF({ ...f, name })} placeholder="Groceries" />
        </Field>
        <View style={{ flexDirection: "row", gap: 12 }}>
          <Field label="Amount" style={{ flex: 1 }}>
            <Input value={f.amount} onChangeText={(amount) => setF({ ...f, amount })} keyboardType="decimal-pad" placeholder="400" />
          </Field>
          <Field label="Every" style={{ flex: 1 }}>
            <Select
              value={f.period}
              onChange={(period) => period && setF({ ...f, period })}
              options={[
                { value: "week", label: "week" },
                { value: "month", label: "month" },
                { value: "quarter", label: "quarter" },
                { value: "year", label: "year" },
              ]}
            />
          </Field>
        </View>
        <Field label="Leftover money" hint="Rollover carries unspent (or overspent) amounts into the next period.">
          <Segmented
            value={f.auto_budget}
            onChange={(auto_budget) => setF({ ...f, auto_budget })}
            options={[
              { value: "reset", label: "Starts fresh" },
              { value: "rollover", label: "Rolls over" },
            ]}
          />
        </Field>
        <Field label={`Categories${f.category_ids.length ? ` (${f.category_ids.length})` : ""}`}>
          <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 6 }}>
            {expenseCats.map((x) => {
              const on = f.category_ids.includes(x.id);
              return <Chip key={x.id} label={idx.fullName(x)} selected={on} onPress={() => setF({ ...f, category_ids: on ? f.category_ids.filter((i) => i !== x.id) : [...f.category_ids, x.id] })} />;
            })}
          </View>
        </Field>
        <Field label="Colour">
          <ColorPicker value={f.color} onChange={(color) => setF({ ...f, color })} colors={ACCOUNT_COLORS} />
        </Field>
        <ErrorNote error={save.error ?? remove.error} />
        <View style={{ flexDirection: "row", gap: 10 }}>
          {b && (
            <Button
              title="Delete"
              icon={Trash2}
              variant="danger"
              onPress={async () => {
                if (await confirm("Delete this budget?")) remove.mutate();
              }}
            />
          )}
          <Button title="Save" variant="primary" flex loading={save.isPending} disabled={!f.name.trim() || !f.amount} onPress={() => save.mutate()} />
        </View>
      </SheetBody>
    </Sheet>
  );
}

function GoalCard({ g, onEdit }: { g: Goal; onEdit: () => void }) {
  const { c } = useTheme();
  const saved = toNum(g.saved_amount);
  const target = toNum(g.target_amount);
  const pct = target ? Math.min(100, (saved / target) * 100) : 0;
  const done = saved >= target;
  const toast = useToast();
  const refresh = useLedgerRefresh();
  const [adding, setAdding] = useState("");
  const add = useMutation({
    mutationFn: (amount: number) => patch(`/piggy-banks/${g.id}`, { saved_amount: (saved + amount).toFixed(2) }),
    onSuccess: () => {
      setAdding("");
      refresh();
      toast("Saved");
    },
    onError: (e) => toast((e as Error).message, { tone: "neg" }),
  });
  return (
    <Card style={{ padding: 18 }}>
      <Pressable onPress={onEdit}>
        <View style={{ flexDirection: "row", alignItems: "flex-start", gap: 10 }}>
          <T v="title" style={{ flex: 1 }}>
            {g.name}
          </T>
          {done ? <Badge tone="pos">reached</Badge> : g.target_date ? <Badge>{relDays(g.target_date)}</Badge> : null}
        </View>
        <View style={{ flexDirection: "row", alignItems: "baseline", marginTop: 12 }}>
          <Money value={saved} currency={g.currency} v="display" style={{ flex: 1 }} />
          <T v="small" tone="muted">
            of <Money value={target} currency={g.currency} v="small" tone="muted" />
          </T>
        </View>
        <View style={{ marginTop: 10 }}>
          <Progress value={pct} color={g.color ?? c.accent} height={10} />
        </View>
        <T v="caption" tone="muted" style={{ marginTop: 8 }}>
          {done ? "Done. Well saved." : g.monthly_needed && g.target_date ? `${money(g.monthly_needed, g.currency)} a month to reach it by ${date(g.target_date)}` : `${money(target - saved, g.currency)} to go`}
        </T>
      </Pressable>
      {!done && (
        <View style={{ flexDirection: "row", gap: 8, marginTop: 14 }}>
          <Input value={adding} onChangeText={setAdding} placeholder="Add an amount" keyboardType="decimal-pad" style={{ flex: 1, minHeight: 40 }} />
          <Button
            title="Add"
            size="sm"
            style={{ height: 42 }}
            loading={add.isPending}
            disabled={!adding}
            onPress={() => {
              const n = Number(parseAmount(adding));
              if (n) add.mutate(n);
            }}
          />
        </View>
      )}
    </Card>
  );
}

function GoalEditor({ goal, onClose }: { goal: Goal | "new"; onClose: () => void }) {
  const g = goal === "new" ? null : goal;
  const [f, setF] = useState(
    g
      ? { name: g.name, target_amount: amountInput(g.target_amount), saved_amount: amountInput(g.saved_amount), currency: g.currency, target_date: g.target_date, color: g.color ?? ACCOUNT_COLORS[1] }
      : { name: "", target_amount: "", saved_amount: "", currency: mainCurrency(), target_date: null as string | null, color: ACCOUNT_COLORS[1] },
  );
  const toast = useToast();
  const refresh = useLedgerRefresh();
  const save = useMutation({
    mutationFn: () => {
      const body = { name: f.name.trim(), target_amount: parseAmount(f.target_amount), saved_amount: parseAmount(f.saved_amount || "0"), currency: f.currency, target_date: f.target_date, color: f.color };
      return g ? patch(`/piggy-banks/${g.id}`, body) : post("/piggy-banks", body);
    },
    onSuccess: () => {
      refresh();
      toast("Goal saved");
      onClose();
    },
  });
  const remove = useMutation({
    mutationFn: () => del(`/piggy-banks/${g!.id}`),
    onSuccess: () => {
      refresh();
      toast("Goal deleted");
      onClose();
    },
  });
  return (
    <Sheet open onClose={onClose} title={g ? "Edit goal" : "New savings goal"}>
      <SheetBody>
        <Field label="What for">
          <Input autoFocus={!g} value={f.name} onChangeText={(name) => setF({ ...f, name })} placeholder="Summer holiday" />
        </Field>
        <View style={{ flexDirection: "row", gap: 12 }}>
          <Field label="Target" style={{ flex: 1 }}>
            <Input value={f.target_amount} onChangeText={(target_amount) => setF({ ...f, target_amount })} keyboardType="decimal-pad" placeholder="1500" />
          </Field>
          <Field label="Saved so far" style={{ flex: 1 }}>
            <Input value={f.saved_amount} onChangeText={(saved_amount) => setF({ ...f, saved_amount })} keyboardType="decimal-pad" placeholder="0" />
          </Field>
        </View>
        <Field label="Currency">
          <Input value={f.currency} onChangeText={(currency) => setF({ ...f, currency: currency.toUpperCase() })} maxLength={3} autoCapitalize="characters" autoCorrect={false} />
        </Field>
        <Field label="By when" hint="Optional. Tallied works out the monthly amount.">
          <DateField value={f.target_date} onChange={(target_date) => setF({ ...f, target_date })} placeholder="No deadline" clearable />
        </Field>
        <Field label="Colour">
          <ColorPicker value={f.color} onChange={(color) => setF({ ...f, color })} colors={ACCOUNT_COLORS} />
        </Field>
        <ErrorNote error={save.error ?? remove.error} />
        <View style={{ flexDirection: "row", gap: 10 }}>
          {g && (
            <Button
              title="Delete"
              icon={Trash2}
              variant="danger"
              onPress={async () => {
                if (await confirm("Delete this goal?")) remove.mutate();
              }}
            />
          )}
          <Button title="Save" variant="primary" flex loading={save.isPending} disabled={!f.name.trim() || !f.target_amount || f.currency.length !== 3} onPress={() => save.mutate()} />
        </View>
      </SheetBody>
    </Sheet>
  );
}
