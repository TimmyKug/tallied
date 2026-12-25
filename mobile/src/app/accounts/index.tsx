import { router, Stack } from "expo-router";
import { CreditCard, Landmark, PiggyBank, Plus, Wallet } from "lucide-react-native";
import { useState } from "react";
import { View } from "react-native";
import { CurrencyNote } from "@/components/CurrencyNote";
import { DuplicatesBanner } from "@/components/DuplicatesBanner";
import { NewAccount } from "@/components/NewAccount";
import { Button, Card, Empty, ErrorState, IconButton, LoadingList, Money, Screen, T } from "@/components/ui";
import { ACCOUNT_GROUPS, maskIban, ROLE_LABELS } from "@/lib/accounts";
import { useCurrencies, useTotal } from "@/lib/currencies";
import { date, isOwn, mainCurrency, toNum } from "@/lib/format";
import { useAccounts } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import { totalInMain } from "@/lib/totals";
import type { Account } from "@/lib/types";

const ICONS = [Landmark, PiggyBank, CreditCard, Wallet];

function subtitle(a: Account) {
  return maskIban(a.iban) ?? (a.valued_at ? `Market value · ${date(a.valued_at)}` : (ROLE_LABELS[a.role ?? ""] ?? a.type));
}

export default function Accounts() {
  const { c } = useTheme();
  const q = useAccounts();
  const [adding, setAdding] = useState(false);
  const own = (q.data ?? []).filter((a) => isOwn(a.type));
  const counted = own.filter((a) => a.include_in_net_worth);
  const total = useTotal(counted.map((a) => [a.balance, a.currency]));
  const fx = useCurrencies().data;

  return (
    <>
      <Stack.Screen options={{ title: "", headerRight: () => <IconButton icon={Plus} label="Add account" tone="accent" onPress={() => setAdding(true)} /> }} />
      <Screen
        title="Accounts"
        subtitle={own.length ? <T v="small" tone="muted">Together <Money value={total.sum} v="small" weight="semibold" /></T> : undefined}
        onRefresh={() => q.refetch()}
      >
        <CurrencyNote missing={total.missing} style={{ marginBottom: 14 }} />
        <DuplicatesBanner />
        {q.error && !q.data ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : q.isPending ? (
          <LoadingList rows={4} />
        ) : !own.length ? (
          <Card>
            <Empty icon={Landmark} title="No accounts yet" action={<Button title="Add your first account" variant="primary" onPress={() => setAdding(true)} />}>
              Accounts are also created automatically when you import a statement or connect a bank.
            </Empty>
          </Card>
        ) : (
          ACCOUNT_GROUPS.map((g, gi) => {
            const list = own.filter(g.match);
            if (!list.length) return null;
            const Icon = ICONS[gi];
            const { sum } = totalInMain(counted.filter(g.match).map((a) => [a.balance, a.currency]), fx, mainCurrency());
            return (
              <View key={g.title} style={{ marginBottom: 22 }}>
                <View style={{ flexDirection: "row", alignItems: "center", gap: 8, marginBottom: 10, paddingHorizontal: 4 }}>
                  <Icon size={15} color={c.muted} />
                  <T v="label" tone="muted" style={{ flex: 1 }}>
                    {g.title}
                  </T>
                  <Money value={sum} v="caption" tone="faint" />
                </View>
                <View style={{ gap: 10 }}>
                  {list.map((a) => (
                    <Card key={a.id} onPress={() => router.push(`/accounts/${a.id}`)} style={{ overflow: "hidden", padding: 18, paddingTop: 20 }}>
                      <View style={{ position: "absolute", top: 0, left: 0, right: 0, height: 4, backgroundColor: a.color ?? c.faint }} />
                      <View style={{ flexDirection: "row", alignItems: "flex-start" }}>
                        <View style={{ flex: 1 }}>
                          <T v="title" numberOfLines={1}>
                            {a.name}
                          </T>
                          <T v="caption" tone="faint" style={{ marginTop: 2 }}>
                            {subtitle(a)}
                          </T>
                        </View>
                        {!a.active && (
                          <T v="caption" tone="faint">
                            closed
                          </T>
                        )}
                      </View>
                      <Money value={a.balance} currency={a.currency} v="display" tone={toNum(a.balance) < 0 ? "neg" : "text"} style={{ marginTop: 16 }} />
                    </Card>
                  ))}
                </View>
              </View>
            );
          })
        )}
      </Screen>
      <NewAccount open={adding} onClose={() => setAdding(false)} />
    </>
  );
}
