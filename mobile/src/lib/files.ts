// Saving and sharing files (exports, letters).

import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { Platform } from "react-native";
import { apiServer, apiToken } from "./api";
import { safeFileName } from "./format";

export async function shareText(name: string, text: string, mimeType = "text/plain") {
  if (Platform.OS === "web") {
    return saveInBrowser(name, new Blob([text], { type: mimeType }));
  }
  const file = new File(Paths.cache, name);
  if (file.exists) file.delete();
  file.create();
  file.write(text);
  await Sharing.shareAsync(file.uri, { mimeType, dialogTitle: name, UTI: mimeType === "text/csv" ? "public.comma-separated-values-text" : undefined });
}

/** Download a file from the server, byte for byte, and share it. */
export async function shareDownload(name: string, path: string) {
  const url = `${apiServer()}/api${path}`;
  const token = apiToken();
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  if (Platform.OS === "web") {
    const res = await fetch(url, { headers, credentials: "omit" });
    if (!res.ok) throw new Error(`Request failed (${res.status})`);
    return saveInBrowser(name, await res.blob());
  }
  const file = await File.downloadFileAsync(url, new File(Paths.cache, safeFileName(name)), { headers, idempotent: true });
  await Sharing.shareAsync(file.uri, { dialogTitle: name });
}

function saveInBrowser(name: string, blob: Blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
