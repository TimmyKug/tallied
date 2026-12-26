import { useCurrencyChoices } from "@/lib/currencies";
import { Select } from "./ui";

export function CurrencySelect({ value, onChange }: { value: string; onChange: (code: string) => void }) {
  const { mine, others } = useCurrencyChoices(value);
  return <Select value={value} options={[...mine, ...others]} onChange={(code) => code && onChange(code)} title="Currency" />;
}
