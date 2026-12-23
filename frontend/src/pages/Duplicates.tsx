import { Check, Merge } from "lucide-react";
import { useState } from "react";
import { TxSheet } from "@/components/TxSheet";
import { TxRow } from "@/components/TxRow";
import { useToast } from "@/components/toast";
import { Button, Card, Empty, ErrorNote, PageHeader, Skeleton } from "@/components/ui";
import { count, date } from "@/lib/format";
import { useDuplicates, useResolveDuplicates } from "@/lib/queries";

/** Bookings and bank accounts that are here twice: merge them or say they are different. */
export default function Duplicates() {
  const { data, isPending, error } = useDuplicates();
  const resolve = useResolveDuplicates();
  const toast = useToast();
  const [open, setOpen] = useState<number | null>(null);
  const run = (path: string, body: unknown, done: string) => resolve.mutate({ path, body }, { onSuccess: () => toast.ok(done), onError: toast.error });
  const mergeSure = () =>
    resolve.mutate(
      { path: "/duplicates/merge-certain" },
      { onSuccess: (r) => toast.ok(`Merged ${count(r.transactions ?? 0)} transaction${r.transactions === 1 ? "" : "s"}`), onError: toast.error },
    );

  return (
    <div>
      <PageHeader
        title="Duplicates"
        subtitle="The same booking from two sources, e.g. Finanzguru and your bank. Merging keeps categories, tags and notes."
        actions={
          !!data?.sure && (
            <Button variant="primary" icon={Merge} loading={resolve.isPending} onClick={mergeSure}>
              Merge all certain ones
            </Button>
          )
        }
      />
      <ErrorNote error={error} />
      {isPending ? (
        <Skeleton className="h-40" />
      ) : !data?.count ? (
        <Card>
          <Empty icon={Check} title="No duplicates">
            Tallied checks after every import and bank sync. To merge two transactions yourself, select both in Transactions.
          </Empty>
        </Card>
      ) : (
        <div className="space-y-4">
          {data.accounts.map((a) => (
            <Card key={`${a.keep_id}-${a.drop_id}`} className="p-5">
              <div className="font-semibold">
                “{a.drop}” and “{a.keep}” look like the same account
              </div>
              <p className="mt-1 text-sm text-muted">
                {count(a.matched)} of {count(a.overlap)} transactions in the period both cover match. Merging moves everything into “{a.keep}”, and the bank connection continues there.
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                <Button
                  variant="primary"
                  icon={Merge}
                  disabled={resolve.isPending}
                  onClick={() => confirm(`Merge "${a.drop}" into "${a.keep}"? This can't be undone.`) && run(`/accounts/${a.drop_id}/merge-into/${a.keep_id}`, undefined, `Merged into ${a.keep}`)}
                >
                  Merge accounts
                </Button>
                <Button disabled={resolve.isPending} onClick={() => run("/duplicates/dismiss", { accounts: [[a.keep_id, a.drop_id]] }, "Kept as two accounts")}>
                  Different accounts
                </Button>
              </div>
            </Card>
          ))}
          {data.transactions.map((p) => {
            const ids = [p.a.id, p.b.id];
            return (
              <Card key={ids.join("-")} className="overflow-hidden">
                <div className="flex items-center justify-between border-b border-line/60 bg-surface-2/50 px-4 py-2 text-xs text-muted sm:px-5">
                  <span className="font-medium">{p.days ? `${date(p.a.date)} and ${date(p.b.date)}` : date(p.a.date, "day")}</span>
                  <span>{p.sure ? "certain" : "possible"}</span>
                </div>
                <div className="divide-y divide-line/50">
                  <TxRow s={p.a} onClick={() => setOpen(p.a.id)} />
                  <TxRow s={p.b} onClick={() => setOpen(p.b.id)} />
                </div>
                <div className="flex justify-end gap-2 border-t border-line/60 px-4 py-3 sm:px-5">
                  <Button size="sm" disabled={resolve.isPending} onClick={() => run("/duplicates/dismiss", { transactions: [ids] }, "Kept both")}>
                    Keep both
                  </Button>
                  <Button size="sm" variant="primary" icon={Merge} disabled={resolve.isPending} onClick={() => run("/duplicates/merge", { transactions: [ids] }, "Merged")}>
                    Merge
                  </Button>
                </div>
              </Card>
            );
          })}
          {data.count > data.accounts.length + data.transactions.length && (
            <p className="text-center text-sm text-muted">{count(data.count - data.accounts.length - data.transactions.length)} more after these.</p>
          )}
        </div>
      )}
      <TxSheet id={open} onClose={() => setOpen(null)} />
    </div>
  );
}
