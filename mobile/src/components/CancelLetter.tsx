import * as Clipboard from "expo-clipboard";
import { Copy, Mail, Share2 } from "lucide-react-native";
import { useEffect, useMemo, useState } from "react";
import { Linking, Share, View } from "react-native";
import { cancellationLetter } from "@/lib/letter";
import { useMe } from "@/lib/queries";
import { getPref, setPref } from "@/lib/storage";
import { useTheme } from "@/lib/theme";
import type { Subscription } from "@/lib/types";
import { useToast } from "./toast";
import { Button, Field, Input, Segmented, Sheet, SheetBody, T } from "./ui";

type Sender = { name?: string; address?: string; lang?: "de" | "en" };

/** Writes a cancellation letter for a subscription, to copy, share or send by e-mail.
 *  Name and address stay on this phone; they never go to the server. */
export function CancelLetter({ sub, onClose }: { sub: Subscription; onClose: () => void }) {
  const { c } = useTheme();
  const me = useMe().data;
  const toast = useToast();
  const [f, setF] = useState({ name: me?.name ?? "", address: "", lang: ((me?.locale ?? "de").startsWith("en") ? "en" : "de") as "de" | "en", provider: sub.name, customerNumber: "" });
  useEffect(() => {
    getPref("letter-sender").then((raw) => {
      if (!raw) return;
      try {
        const s = JSON.parse(raw) as Sender;
        setF((x) => ({ ...x, name: s.name ?? x.name, address: s.address ?? x.address, lang: s.lang ?? x.lang }));
      } catch {
        // ignore a broken saved value
      }
    });
  }, []);
  const letter = useMemo(() => cancellationLetter({ ...f, mandateId: sub.mandate_id, contractEnd: sub.contract_end }), [f, sub]);
  const remember = () => setPref("letter-sender", JSON.stringify({ name: f.name, address: f.address, lang: f.lang }));
  return (
    <Sheet open onClose={onClose} title="Cancellation letter" fill>
      <SheetBody>
        <Segmented
          value={f.lang}
          onChange={(lang) => setF({ ...f, lang })}
          options={[
            { value: "de", label: "Deutsch" },
            { value: "en", label: "English" },
          ]}
          style={{ marginBottom: 14 }}
        />
        <Field label="Provider">
          <Input value={f.provider} onChangeText={(provider) => setF({ ...f, provider })} />
        </Field>
        <Field label="Customer number">
          <Input value={f.customerNumber} onChangeText={(customerNumber) => setF({ ...f, customerNumber })} placeholder="if you have one" />
        </Field>
        <Field label="Your name">
          <Input value={f.name} onChangeText={(name) => setF({ ...f, name })} />
        </Field>
        <Field label="Your address" hint="Kept on this phone only.">
          <Input value={f.address} onChangeText={(address) => setF({ ...f, address })} multiline />
        </Field>
        <View style={{ backgroundColor: c.surface2, borderRadius: 16, padding: 14, marginBottom: 10 }}>
          <T v="small" selectable style={{ lineHeight: 20 }}>
            {letter.body}
          </T>
        </View>
        <T v="caption" tone="faint" style={{ marginBottom: 14 }}>
          Send it so you can prove it arrived: by e-mail or the provider's cancel button for online contracts ("Verträge hier kündigen"), otherwise by registered letter.
        </T>
        <View style={{ flexDirection: "row", gap: 8 }}>
          <Button
            title="Copy"
            icon={Copy}
            flex
            onPress={async () => {
              remember();
              await Clipboard.setStringAsync(letter.body);
              toast("Copied");
            }}
          />
          <Button
            title="E-mail"
            icon={Mail}
            flex
            onPress={() => {
              remember();
              Linking.openURL(`mailto:?subject=${encodeURIComponent(letter.subject)}&body=${encodeURIComponent(letter.body)}`).catch(() => toast("No e-mail app found", { tone: "neg" }));
            }}
          />
          <Button
            title="Share"
            icon={Share2}
            flex
            onPress={() => {
              remember();
              Share.share({ title: letter.subject, message: letter.body });
            }}
          />
        </View>
      </SheetBody>
    </Sheet>
  );
}
