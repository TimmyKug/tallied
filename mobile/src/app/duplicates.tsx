import { router } from "expo-router";
import { Check, Merge } from "lucide-react-native";
import { View } from "react-native";
import { useToast } from "@/components/toast";
import { TxRow } from "@/components/TxRow";
import { Button, Card, Divider, Empty, ErrorState, LoadingList, Screen, T } from "@/components/ui";
import { confirm } from "@/lib/confirm";
import { count, date } from "@/lib/format";
import { useDuplicates, useResolveDuplicates } from "@/lib/queries";

/** Bookings and bank accounts that are here twice: merge them or say they are different. */
export default function Duplicates() {
  const q = useDuplicates();
  const resolve = useResolveDuplicates();
  const toast = useToast();
  const data = q.data;
  const fail = (e: unknown) => toast((e as Error).message, { tone: "neg" });
  const run = (path: string, body: unknown, done: string) => resolve.mutate({ path, body }, { onSuccess: () => toast(done), onError: fail });
  const hidden = data ? data.count - data.accounts.length - data.transactions.length : 0;

  return (
    <Screen title="Duplicates" onRefresh={() => q.refetch()}>
      <T v="small" tone="muted" style={{ marginBottom: 16 }}>
        The same booking from two sources, e.g. Finanzguru and your bank. Merging keeps categories, tags and notes.
      </T>
      {q.error && !data ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !data ? (
        <LoadingList rows={4} />
      ) : !data.count ? (
        <Card>
          <Empty icon={Check} title="No duplicates">
            Tallied checks after every import and bank sync. To merge two transactions yourself, hold one in Transactions, then select the other.
          </Empty>
        </Card>
      ) : (
        <View style={{ gap: 14 }}>
          {data.sure > 0 && (
            <Button
              title="Merge all certain ones"
              icon={Merge}
              variant="primary"
              loading={resolve.isPending}
              onPress={() =>
                resolve.mutate(
                  { path: "/duplicates/merge-certain" },
                  { onSuccess: (r) => toast(`Merged ${count(r.transactions ?? 0)} transaction${r.transactions === 1 ? "" : "s"}`), onError: fail },
                )
              }
            />
          )}
          {data.accounts.map((a) => (
            <Card key={`${a.keep_id}-${a.drop_id}`} style={{ padding: 16, gap: 12 }}>
              <T v="title">
                “{a.drop}” and “{a.keep}” look like the same account
              </T>
              <T v="small" tone="muted">
                {count(a.matched)} of {count(a.overlap)} transactions in the period both cover match. Merging moves everything into “{a.keep}”, and the bank connection continues there.
              </T>
              <Button
                title="Merge accounts"
                icon={Merge}
                variant="primary"
                disabled={resolve.isPending}
                onPress={async () => {
                  if (await confirm(`Merge into “${a.keep}”?`, `“${a.drop}” is removed. This can't be undone.`, "Merge")) run(`/accounts/${a.drop_id}/merge-into/${a.keep_id}`, undefined, `Merged into ${a.keep}`);
                }}
              />
              <Button title="Different accounts" disabled={resolve.isPending} onPress={() => run("/duplicates/dismiss", { accounts: [[a.keep_id, a.drop_id]] }, "Kept as two accounts")} />
            </Card>
          ))}
          {data.transactions.map((p) => {
            const ids = [p.a.id, p.b.id];
            return (
              <Card key={ids.join("-")} style={{ overflow: "hidden" }}>
                <View style={{ flexDirection: "row", paddingHorizontal: 16, paddingVertical: 10 }}>
                  <T v="caption" tone="muted" style={{ flex: 1 }}>
                    {p.days ? `${date(p.a.date)} and ${date(p.b.date)}` : date(p.a.date, "day")}
                  </T>
                  <T v="caption" tone="faint">
                    {p.sure ? "certain" : "possible"}
                  </T>
                </View>
                <TxRow s={p.a} onPress={() => router.push(`/tx/${p.a.id}`)} />
                <Divider inset={66} />
                <TxRow s={p.b} onPress={() => router.push(`/tx/${p.b.id}`)} />
                <View style={{ flexDirection: "row", gap: 8, padding: 12 }}>
                  <Button title="Keep both" size="sm" flex disabled={resolve.isPending} onPress={() => run("/duplicates/dismiss", { transactions: [ids] }, "Kept both")} />
                  <Button title="Merge" size="sm" variant="primary" icon={Merge} flex disabled={resolve.isPending} onPress={() => run("/duplicates/merge", { transactions: [ids] }, "Merged")} />
                </View>
              </Card>
            );
          })}
          {hidden > 0 && (
            <T v="small" tone="muted" center>
              {count(hidden)} more after these.
            </T>
          )}
        </View>
      )}
    </Screen>
  );
}
