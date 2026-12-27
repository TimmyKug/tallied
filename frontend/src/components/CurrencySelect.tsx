import { useCurrencyChoices } from "@/lib/currencies";
import { Select } from "./ui";

export function CurrencySelect({ value, onChange }: { value: string; onChange: (code: string) => void }) {
  const { mine, others } = useCurrencyChoices(value);
  const options = (list: typeof mine) => list.map((o) => <option key={o.value} value={o.value}>{o.label}</option>);
  return (
    <Select required value={value} onChange={(e) => onChange(e.target.value)}>
      <optgroup label="In use">{options(mine)}</optgroup>
      <optgroup label="All currencies">{options(others)}</optgroup>
    </Select>
  );
}
