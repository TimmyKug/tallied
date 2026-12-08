import { Copy, Mail } from "lucide-react";
import { useMemo, useState } from "react";
import { useToast } from "@/components/toast";
import { Button, Dialog, Field, Input, Select, Textarea } from "@/components/ui";
import { cancellationLetter } from "@/lib/letter";
import { useMe } from "@/lib/queries";
import type { Subscription } from "@/lib/types";

// Name and address stay in this browser only; they never go to the server.
const KEY = "tallied-letter-sender";
const load = (): { name?: string; address?: string; lang?: "de" | "en" } => {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "{}");
  } catch {
    return {};
  }
};

/** Writes a cancellation letter for a subscription, to copy or send by e-mail. */
export function CancelLetter({ sub, open, onClose }: { sub: Subscription; open: boolean; onClose: () => void }) {
  const me = useMe().data;
  const saved = load();
  const [f, setF] = useState({
    name: saved.name ?? me?.name ?? "",
    address: saved.address ?? "",
    lang: saved.lang ?? ((me?.locale ?? "de").startsWith("en") ? "en" : "de"),
    provider: sub.name,
    customerNumber: "",
  });
  const toast = useToast();
  const letter = useMemo(
    () => cancellationLetter({ ...f, lang: f.lang as "de" | "en", mandateId: sub.mandate_id, contractEnd: sub.contract_end }),
    [f, sub],
  );
  const remember = () => localStorage.setItem(KEY, JSON.stringify({ name: f.name, address: f.address, lang: f.lang }));
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  return (
    <Dialog open={open} onClose={onClose} title="Cancellation letter" wide>
      <div className="grid gap-5 md:grid-cols-[16rem_1fr]">
        <div className="space-y-3">
          <Field label="Provider"><Input value={f.provider} onChange={set("provider")} /></Field>
          <Field label="Customer number"><Input value={f.customerNumber} onChange={set("customerNumber")} placeholder="if you have one" /></Field>
          <Field label="Your name"><Input value={f.name} onChange={set("name")} /></Field>
          <Field label="Your address" hint="Kept in this browser only.">
            <Textarea value={f.address} onChange={set("address")} rows={3} />
          </Field>
          <Field label="Language">
            <Select value={f.lang} onChange={set("lang")}>
              <option value="de">Deutsch</option>
              <option value="en">English</option>
            </Select>
          </Field>
        </div>
        <div className="flex min-w-0 flex-col gap-3">
          <pre className="max-h-[26rem] flex-1 overflow-auto whitespace-pre-wrap rounded-2xl bg-surface-2 p-4 font-sans text-[13px] leading-relaxed">{letter.body}</pre>
          <p className="text-xs text-faint">
            Send it so you can prove it arrived: by e-mail or the provider's cancel button for online contracts ("Verträge hier kündigen"), otherwise by registered letter.
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              icon={Copy}
              onClick={async () => {
                remember();
                await navigator.clipboard.writeText(letter.body);
                toast.ok("Copied");
              }}
            >
              Copy
            </Button>
            <Button
              icon={Mail}
              onClick={() => {
                remember();
                location.href = `mailto:?subject=${encodeURIComponent(letter.subject)}&body=${encodeURIComponent(letter.body)}`;
              }}
            >
              E-mail
            </Button>
          </div>
        </div>
      </div>
    </Dialog>
  );
}
