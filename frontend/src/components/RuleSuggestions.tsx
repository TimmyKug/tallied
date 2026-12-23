import { ArrowLeftRight } from "lucide-react";
import { useNavigate } from "react-router";
import { useToast } from "@/components/toast";
import { Button } from "@/components/ui";
import { cx, money } from "@/lib/format";
import { useDismissSuggestion, useRuleSuggestions } from "@/lib/queries";

/** Rules Tallied offers to add, e.g. for the bank's debits to a connected PayPal account. */
export function RuleSuggestions({ className }: { className?: string }) {
  const { data } = useRuleSuggestions();
  const dismiss = useDismissSuggestion();
  const navigate = useNavigate();
  const toast = useToast();
  if (!data?.length) return null;
  return (
    <div className={cx("space-y-3", className)}>
      {data.map((s) => (
        <div key={s.account_id} className="animate-in flex flex-wrap items-center gap-3 rounded-2xl border border-accent/30 bg-accent-soft px-4 py-3 text-sm">
          <ArrowLeftRight className="size-5 shrink-0 text-accent" />
          <p className="min-w-60 flex-1">
            <strong className="font-semibold">{s.count} payments to {s.payee}</strong> ({money(s.total, s.currency)}) count as spending, but {s.payee} is your account “{s.account_name}”. If your purchases there are in Tallied too, they count twice. Make these payments transfers?
          </p>
          <div className="flex gap-2">
            <Button size="sm" variant="ghost" loading={dismiss.isPending && dismiss.variables === s.account_id} onClick={() => dismiss.mutate(s.account_id, { onError: (e) => toast.error(e) })}>No thanks</Button>
            <Button size="sm" variant="primary" onClick={() => navigate(`/rules?suggestion=${s.account_id}`)}>Review rule</Button>
          </div>
        </div>
      ))}
    </div>
  );
}
