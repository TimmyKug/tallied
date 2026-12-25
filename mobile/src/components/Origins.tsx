import { FileText, Landmark } from "lucide-react-native";
import { ORIGIN_TEXT, originKinds } from "@/lib/origins";
import { useTheme } from "@/lib/theme";
import type { Origin } from "@/lib/types";

/** Small marks in lists: from a connection, from a file, or both; none if entered by hand. */
export function OriginMarks({ origins }: { origins?: Origin[] }) {
  const { c } = useTheme();
  return originKinds(origins).map((kind) => {
    const Icon = kind === "file" ? FileText : Landmark;
    return <Icon key={kind} size={12} color={c.faint} accessibilityLabel={ORIGIN_TEXT[kind]} />;
  });
}
