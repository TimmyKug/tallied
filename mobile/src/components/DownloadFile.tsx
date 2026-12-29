import { useMutation } from "@tanstack/react-query";
import { Download } from "lucide-react-native";
import { useToast } from "@/components/toast";
import { Button, IconButton } from "@/components/ui";
import { shareDownload } from "@/lib/files";
import { fileSize } from "@/lib/format";

/** Save or share the file an import was made from, exactly as it was uploaded. */
export function DownloadFile({ batchId, name, size, text }: { batchId: number; name: string; size: number; text?: boolean }) {
  const toast = useToast();
  const { mutate, isPending } = useMutation({
    mutationFn: () => shareDownload(name, `/imports/${batchId}/file`),
    onError: () => toast("Couldn't download the file.", { tone: "neg" }),
  });
  const label = `Download the original file (${fileSize(size)})`;
  const onPress = () => {
    if (!isPending) mutate();
  };
  return text ? <Button title={label} size="sm" icon={Download} loading={isPending} onPress={onPress} /> : <IconButton icon={Download} label={label} onPress={onPress} />;
}
