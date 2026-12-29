import { useQuery } from "@tanstack/react-query";
import { ChevronRight, Copy } from "lucide-react";
import { useState } from "react";
import { get } from "@/lib/api";
import { date } from "@/lib/format";
import { originLabel } from "@/lib/origins";
import { rawText } from "@/lib/raw";
import type { RawData } from "@/lib/types";
import { DownloadFile } from "./DownloadFile";
import { useToast } from "./toast";
import { IconButton, Spinner } from "./ui";

/** What the bank or file sent for this transaction, folded away until asked for. */
export function OriginalData({ txId }: { txId: number }) {
  const [open, setOpen] = useState(false);
  const { data, error } = useQuery({
    queryKey: ["transactions", "raw", txId],
    queryFn: () => get<RawData[]>(`/transactions/${txId}/raw`),
    enabled: open,
  });
  return (
    <div>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex items-center gap-1 text-[13px] font-medium text-muted hover:text-ink">
        <ChevronRight className={`size-3.5 transition-transform ${open ? "rotate-90" : ""}`} />
        Original data
      </button>
      {open && (
        <div className="mt-2 space-y-4">
          {error ? (
            <p className="text-sm text-muted">{error instanceof Error ? error.message : "Couldn't load it."}</p>
          ) : !data ? (
            <Spinner className="size-4" />
          ) : !data.length ? (
            <p className="text-sm text-muted">Nothing was kept for this transaction.</p>
          ) : (
            data.map((r, i) => (
              <section key={i} className="space-y-2">
                <p className="text-xs text-muted">
                  {[originLabel(r.origin).title, r.origin.at && date(r.origin.at), r.pending ? "pending" : "booked"].filter(Boolean).join(" · ")}
                </p>
                {r.original == null ? (
                  <p className="text-sm text-muted">The original wasn't kept when this was imported.</p>
                ) : (
                  <Block title={r.origin.source === "tricount" ? "From Tricount" : r.origin.kind === "file" ? "From the file" : "From the bank"} text={rawText(r.original)} />
                )}
                {r.file && <DownloadFile batchId={r.file.batch_id} size={r.file.size} text />}
                <Block title="What Tallied read" text={rawText(r.fields)} />
              </section>
            ))
          )}
        </div>
      )}
    </div>
  );
}

function Block({ title, text }: { title: string; text: string }) {
  const toast = useToast();
  return (
    <div className="rounded-xl border border-line">
      <div className="flex items-center justify-between py-1 pr-1 pl-3">
        <span className="text-xs text-muted">{title}</span>
        <IconButton icon={Copy} label={`Copy: ${title}`} onClick={() => navigator.clipboard.writeText(text).then(() => toast.ok("Copied"))} />
      </div>
      <pre className="max-h-80 overflow-auto border-t border-line p-3 font-mono text-xs leading-relaxed">{text}</pre>
    </div>
  );
}
