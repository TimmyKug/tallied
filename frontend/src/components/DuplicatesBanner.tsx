import { ChevronRight, Merge } from "lucide-react";
import { Link } from "react-router";
import { useDuplicates } from "@/lib/queries";

/** Points to /duplicates while there is something to look at. */
export function DuplicatesBanner() {
  const { data } = useDuplicates();
  if (!data?.count) return null;
  return (
    <Link to="/duplicates" className="mb-4 flex items-center gap-3 rounded-2xl bg-accent-soft p-3 text-sm transition hover:brightness-105">
      <Merge className="size-4 shrink-0 text-accent" />
      <span className="min-w-0 flex-1">
        {data.accounts.length > 0 ? "An account seems to be here twice." : data.count === 1 ? "1 transaction may be here twice." : `${data.count} transactions may be here twice.`}
      </span>
      <span className="font-medium text-accent">Review</span>
      <ChevronRight className="size-4 text-accent" />
    </Link>
  );
}
