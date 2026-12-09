// Small persisted values: secrets in the platform keystore (SecureStore), on web in
// localStorage (the web build is only for development and screenshots).

import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

const web = Platform.OS === "web";

async function read(key: string): Promise<string | null> {
  if (web) return globalThis.localStorage?.getItem(`tallied.${key}`) ?? null;
  return SecureStore.getItemAsync(`tallied.${key}`);
}

async function write(key: string, value: string | null) {
  if (web) {
    if (value === null) globalThis.localStorage?.removeItem(`tallied.${key}`);
    else globalThis.localStorage?.setItem(`tallied.${key}`, value);
    return;
  }
  if (value === null) await SecureStore.deleteItemAsync(`tallied.${key}`);
  else await SecureStore.setItemAsync(`tallied.${key}`, value);
}

export const getSecret = read;
export const setSecret = write;
export const getPref = read;
export const setPref = (key: string, value: string | null) => write(key, value);
