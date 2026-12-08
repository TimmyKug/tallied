import { useQuery } from "@tanstack/react-query";
import { ExternalLink, FileText, Search } from "lucide-react";
import { useState } from "react";
import { get } from "@/lib/api";
import { date } from "@/lib/format";
import { Input, Spinner } from "./ui";

type Docs = { query: string; documents: { id: number; title: string; created: string | null; url: string }[] };

/** Paperless documents that probably belong to a transaction (owner's session only). */
export function Documents({ txId }: { txId: number }) {
  const [q, setQ] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const { data, error, isFetching } = useQuery({
    queryKey: ["documents", txId, q],
    queryFn: () => get<Docs>(`/transactions/${txId}/documents`, q ? { q } : undefined),
    staleTime: 60_000,
    retry: false,
  });
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between">
        <span className="text-[13px] font-medium text-muted">Documents</span>
        {isFetching && <Spinner className="size-3.5" />}
      </div>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setQ(draft.trim() || null);
        }}
        className="relative mb-2"
      >
        <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-faint" />
        <Input
          aria-label="Search Paperless"
          className="h-9 pl-9"
          placeholder={data?.query ? `Searching for “${data.query}”` : "Search Paperless"}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
      </form>
      {error ? (
        <p className="text-sm text-muted">{error instanceof Error ? error.message : "Paperless is not reachable."}</p>
      ) : data && !data.documents.length ? (
        <p className="text-sm text-muted">Nothing in Paperless around this date{data.query ? ` for “${data.query}”` : ""}.</p>
      ) : (
        <ul className="space-y-1">
          {data?.documents.map((d) => (
            <li key={d.id}>
              <a
                href={d.url}
                target="_blank"
                rel="noreferrer"
                className="flex items-center gap-3 rounded-xl px-2 py-2 transition hover:bg-surface-2"
              >
                <FileText className="size-4 shrink-0 text-accent" />
                <span className="min-w-0 flex-1 truncate text-sm">{d.title}</span>
                <span className="shrink-0 text-xs text-faint">{date(d.created)}</span>
                <ExternalLink className="size-3.5 shrink-0 text-faint" />
              </a>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
