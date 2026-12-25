import { FileText, Landmark } from "lucide-react";
import { ORIGIN_TEXT, originKinds } from "@/lib/origins";
import type { Origin } from "@/lib/types";

/** Small marks in lists: from a connection, from a file, or both; none if entered by hand. */
export function OriginMarks({ origins }: { origins: Origin[] }) {
  return originKinds(origins).map((kind) => {
    const Icon = kind === "file" ? FileText : Landmark;
    return (
      <span key={kind} role="img" title={ORIGIN_TEXT[kind]} aria-label={ORIGIN_TEXT[kind]} className="shrink-0 text-faint">
        <Icon className="size-3" />
      </span>
    );
  });
}
