import { router } from "expo-router";
import { ChevronRight, Merge } from "lucide-react-native";
import { View } from "react-native";
import { useDuplicates } from "@/lib/queries";
import { useTheme } from "@/lib/theme";
import { Card, T } from "./ui";

/** Points to the duplicates screen while there is something to look at. */
export function DuplicatesBanner() {
  const { c } = useTheme();
  const { data } = useDuplicates();
  if (!data?.count) return null;
  return (
    <Card onPress={() => router.push("/duplicates")} style={{ marginBottom: 14 }}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 12, padding: 14 }}>
        <Merge size={18} color={c.accent} />
        <T v="small" style={{ flex: 1 }}>
          {data.accounts.length > 0 ? "An account seems to be here twice." : data.count === 1 ? "1 transaction may be here twice." : `${data.count} transactions may be here twice.`}
        </T>
        <ChevronRight size={16} color={c.accent} />
      </View>
    </Card>
  );
}
