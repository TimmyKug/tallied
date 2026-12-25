import { Link } from "react-router";
import { useCurrencies } from "@/lib/currencies";
import { cx, date } from "@/lib/format";

const list = (names: string[]) => names.join(", ").replace(/, ([^,]*)$/, " and $1");

/** Under totals: that other currencies are converted, what couldn't be, and accounts whose
 *  balance mixes currencies. Shows nothing to somebody with one currency. */
export function CurrencyNote({ missing = [], className }: { missing?: string[]; className?: string }) {
  const { data } = useCurrencies();
  const converted = Object.keys(data?.rates ?? {});
  const left = [...new Set([...missing, ...(data?.unconverted ?? [])])].sort();
  const mixed = data?.mismatched_accounts ?? [];
  if (!converted.length && !left.length && !mixed.length) return null;
  return (
    <div className={cx("space-y-1 text-xs text-faint", className)}>
      {converted.length > 0 && <p>{list(converted)} converted{data?.as_of && <> at exchange rates of {date(data.as_of)}</>}.</p>}
      {left.length > 0 && <p className="text-warn">Not counted: amounts in {list(left)}, as Tallied has no exchange rate for {left.length === 1 ? "it" : "them"}.</p>}
      {mixed.map((a) => (
        <p key={a.id} className="text-warn">
          <Link to={`/accounts/${a.id}`} className="underline">{a.name}</Link> is set to {a.currency} but has bookings in {list(a.bookings)}, so its balance is wrong. Edit the account if it isn't in {a.currency}.
        </p>
      ))}
    </div>
  );
}
