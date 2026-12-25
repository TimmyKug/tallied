import { useMutation, useQuery } from "@tanstack/react-query";
import { LineChart, Plus, Trash2 } from "lucide-react-native";
import { useState } from "react";
import { View } from "react-native";
import { put, get } from "@/lib/api";
import { count, date, money, parseAmount, toNum, todayIso } from "@/lib/format";
import { useLedgerRefresh } from "@/lib/queries";
import type { Account, Holdings as HoldingsData, Position } from "@/lib/types";
import { BalanceArea } from "./charts";
import { useToast } from "./toast";
import { Badge, Button, Card, CardHeader, DateField, Divider, Empty, ErrorNote, IconButton, Input, Money, Sheet, SheetBody, Skeleton, T } from "./ui";

/** Gain against the purchase price, when the bank's numbers allow it (not for bonds quoted in %). */
function gain(p: Position): number | null {
  const qty = toNum(p.quantity);
  if (p.acquisition_price == null || p.price == null || !qty) return null;
  const value = toNum(p.market_value);
  if (Math.abs(toNum(p.price) * qty - value) > Math.max(0.01, value * 0.01)) return null;
  return value - toNum(p.acquisition_price) * qty;
}

/** Securities in a depot: the latest snapshot, its value over time, and a hand-entry form. */
export function Holdings({ account }: { account: Account }) {
  const { data } = useQuery({
    queryKey: ["account", account.id, "holdings"],
    queryFn: () => get<HoldingsData>(`/accounts/${account.id}/holdings`),
  });
  const [editing, setEditing] = useState(false);
  const total = toNum(data?.total);
  const gains = (data?.positions ?? []).map(gain);
  const totalGain = gains.length && gains.every((g) => g != null) ? gains.reduce((a: number, g) => a + (g ?? 0), 0) : null;

  return (
    <Card style={{ marginTop: 16 }}>
      <CardHeader
        title="Holdings"
        subtitle={totalGain != null ? `${money(totalGain, account.currency, { sign: true })} on the purchase price` : data?.valuation_date ? `Valued ${date(data.valuation_date, "long")}` : "Securities in this depot"}
        action={data?.positions.length ? "Update" : "Add"}
        onAction={() => setEditing(true)}
      />
      {!data ? (
        <View style={{ padding: 16 }}>
          <Skeleton height={140} />
        </View>
      ) : !data.positions.length ? (
        <Empty icon={LineChart} title="No holdings yet" action={<Button title="Enter them" onPress={() => setEditing(true)} />}>
          Banks with FinTS depot access fill this in on every sync. Otherwise enter what your broker shows; the depot then counts at market value.
        </Empty>
      ) : (
        <>
          {data.history.length > 1 && (
            <View style={{ paddingHorizontal: 8 }}>
              <BalanceArea id={`depot-${account.id}`} color={account.color ?? undefined} height={170} label="Value" data={data.history.map((p) => ({ date: p.date, value: toNum(p.value) }))} />
            </View>
          )}
          {data.positions.map((p, i) => {
            const g = gain(p);
            const share = total ? (toNum(p.market_value) / total) * 100 : 0;
            return (
              <View key={p.id}>
                {i > 0 && <Divider inset={16} />}
                <View style={{ flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 16, paddingVertical: 12 }}>
                  <View style={{ flex: 1 }}>
                    <T weight="medium" numberOfLines={1}>
                      {p.name}
                    </T>
                    <T v="caption" tone="muted" numberOfLines={1}>
                      {[p.isin, `${count(toNum(p.quantity))} ×`, p.price != null ? `at ${money(p.price, p.currency)}` : null].filter(Boolean).join("  ")}
                    </T>
                  </View>
                  <View style={{ alignItems: "flex-end" }}>
                    <Money value={p.market_value} currency={account.currency} weight="medium" />
                    <T v="caption" num tone="faint">
                      {g != null ? <T v="caption" num tone={g >= 0 ? "pos" : "neg"}>{money(g, account.currency, { sign: true })}  </T> : null}
                      {share.toFixed(share < 10 ? 1 : 0)} %
                    </T>
                  </View>
                </View>
              </View>
            );
          })}
          <Divider />
          <View style={{ flexDirection: "row", alignItems: "center", gap: 8, padding: 16 }}>
            <T v="small" tone="muted" style={{ flex: 1 }}>
              {data.positions.length} {data.positions.length === 1 ? "position" : "positions"}
            </T>
            {data.positions[0]?.source === "fints" && <Badge>from the bank</Badge>}
            <Money value={total} currency={account.currency} weight="semibold" />
          </View>
        </>
      )}
      {editing && <HoldingsEditor account={account} current={data?.positions ?? []} onClose={() => setEditing(false)} />}
    </Card>
  );
}

type Row = { name: string; isin: string; quantity: string; market_value: string };

function HoldingsEditor({ account, current, onClose }: { account: Account; current: Position[]; onClose: () => void }) {
  const [day, setDay] = useState(todayIso());
  const [rows, setRows] = useState<Row[]>(
    current.length
      ? current.map((p) => ({ name: p.name, isin: p.isin, quantity: String(toNum(p.quantity)), market_value: String(toNum(p.market_value)) }))
      : [{ name: "", isin: "", quantity: "", market_value: "" }],
  );
  const refresh = useLedgerRefresh();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () =>
      put(`/accounts/${account.id}/holdings`, {
        valuation_date: day,
        positions: rows
          .filter((r) => r.name.trim() || r.isin.trim())
          .map((r) => ({ name: r.name.trim(), isin: r.isin.trim(), quantity: parseAmount(r.quantity) || "0", market_value: parseAmount(r.market_value) || "0" })),
      }),
    onSuccess: () => {
      refresh();
      toast("Holdings saved");
      onClose();
    },
  });
  const set = (i: number, k: keyof Row, v: string) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <Sheet open onClose={onClose} title="Holdings" fill>
      <SheetBody>
        <T v="small" tone="muted" style={{ marginBottom: 12 }}>
          What the depot holds on one day, as your broker shows it. Saving replaces that day's list; the depot is then valued at the total.
        </T>
        <T v="label" tone="muted" style={{ marginBottom: 6 }}>
          Valued on
        </T>
        <DateField value={day} onChange={(d) => d && setDay(d)} />
        <View style={{ gap: 12, marginTop: 16 }}>
          {rows.map((r, i) => (
            <Card key={i} style={{ padding: 12, gap: 8 }}>
              <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
                <Input placeholder="Name" value={r.name} onChangeText={(v) => set(i, "name", v)} style={{ flex: 1 }} />
                <IconButton icon={Trash2} label="Remove" onPress={() => setRows((rs) => rs.filter((_, j) => j !== i))} />
              </View>
              <View style={{ flexDirection: "row", gap: 8 }}>
                <Input placeholder="ISIN" value={r.isin} maxLength={12} autoCapitalize="characters" onChangeText={(v) => set(i, "isin", v.toUpperCase())} style={{ flex: 1.4, fontFamily: "monospace" }} />
                <Input placeholder="Qty" value={r.quantity} keyboardType="decimal-pad" onChangeText={(v) => set(i, "quantity", v)} style={{ flex: 1 }} />
                <Input placeholder="Value €" value={r.market_value} keyboardType="decimal-pad" onChangeText={(v) => set(i, "market_value", v)} style={{ flex: 1.2 }} />
              </View>
            </Card>
          ))}
          <Button title="Add a position" size="sm" icon={Plus} onPress={() => setRows((rs) => [...rs, { name: "", isin: "", quantity: "", market_value: "" }])} />
        </View>
        <ErrorNote error={save.error} />
        <Button title="Save" variant="primary" size="lg" style={{ marginTop: 16 }} loading={save.isPending} onPress={() => save.mutate()} />
      </SheetBody>
    </Sheet>
  );
}
