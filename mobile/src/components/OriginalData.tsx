import { useQuery } from "@tanstack/react-query";
import * as Clipboard from "expo-clipboard";
import { ChevronDown, ChevronRight, Copy } from "lucide-react-native";
import { useState } from "react";
import { Pressable, ScrollView, View } from "react-native";
import { DownloadFile } from "@/components/DownloadFile";
import { useToast } from "@/components/toast";
import { Card, IconButton, Skeleton, T } from "@/components/ui";
import { get } from "@/lib/api";
import { date } from "@/lib/format";
import { originLabel } from "@/lib/origins";
import { rawText } from "@/lib/raw";
import { useTheme } from "@/lib/theme";
import type { RawData } from "@/lib/types";

/** What the bank or file sent for this transaction, folded away until asked for. */
export function OriginalData({ txId }: { txId: number }) {
  const { c } = useTheme();
  const [open, setOpen] = useState(false);
  const { data, error } = useQuery({
    queryKey: ["transactions", "raw", txId],
    queryFn: () => get<RawData[]>(`/transactions/${txId}/raw`),
    enabled: open,
  });
  const Chevron = open ? ChevronDown : ChevronRight;
  return (
    <View style={{ marginTop: 18 }}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        onPress={() => setOpen(!open)}
        hitSlop={8}
        style={{ flexDirection: "row", alignItems: "center", gap: 4 }}
      >
        <Chevron size={16} color={c.muted} />
        <T v="label" tone="muted">
          Original data
        </T>
      </Pressable>
      {open && (
        <View style={{ marginTop: 10, gap: 18 }}>
          {error ? (
            <T v="small" tone="muted">
              {error instanceof Error ? error.message : "Couldn't load it."}
            </T>
          ) : !data ? (
            <Skeleton height={120} width="100%" radius={16} />
          ) : !data.length ? (
            <T v="small" tone="muted">
              Nothing was kept for this transaction.
            </T>
          ) : (
            data.map((r, i) => (
              <View key={i} style={{ gap: 8 }}>
                <T v="caption" tone="muted">
                  {[originLabel(r.origin).title, r.origin.at && date(r.origin.at), r.pending ? "pending" : "booked"].filter(Boolean).join(" · ")}
                </T>
                {r.original == null ? (
                  <T v="small" tone="muted">
                    The original wasn't kept when this was imported.
                  </T>
                ) : (
                  <Block title={r.origin.source === "tricount" ? "From Tricount" : r.origin.kind === "file" ? "From the file" : "From the bank"} text={rawText(r.original)} />
                )}
                {r.file && <DownloadFile batchId={r.file.batch_id} name={r.origin.name ?? "import"} size={r.file.size} text />}
                <Block title="What Tallied read" text={rawText(r.fields)} />
              </View>
            ))
          )}
        </View>
      )}
    </View>
  );
}

function Block({ title, text }: { title: string; text: string }) {
  const toast = useToast();
  return (
    <Card>
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", paddingLeft: 14 }}>
        <T v="caption" tone="muted">
          {title}
        </T>
        <IconButton icon={Copy} label={`Copy: ${title}`} onPress={() => Clipboard.setStringAsync(text).then(() => toast("Copied"))} />
      </View>
      <ScrollView horizontal contentContainerStyle={{ paddingHorizontal: 14, paddingBottom: 14 }}>
        <T v="caption" selectable style={{ fontFamily: "monospace" }}>
          {text}
        </T>
      </ScrollView>
    </Card>
  );
}
