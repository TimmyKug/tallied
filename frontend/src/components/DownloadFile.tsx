import { Download } from "lucide-react";
import { fileSize } from "@/lib/format";
import { Button, IconButton } from "./ui";

/** Download the file an import was made from, exactly as it was uploaded. */
export function DownloadFile({ batchId, size, text }: { batchId: number; size: number; text?: boolean }) {
  const label = `Download the original file (${fileSize(size)})`;
  const download = () => window.location.assign(`/api/imports/${batchId}/file`);
  return text ? (
    <Button size="sm" icon={Download} onClick={download}>
      {label}
    </Button>
  ) : (
    <IconButton icon={Download} label={label} onClick={download} />
  );
}
