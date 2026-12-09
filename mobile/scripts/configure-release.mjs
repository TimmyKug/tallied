// Usage: node scripts/configure-release.mjs android-v<version>
// Run from mobile/ in the release build: writes the tag's version and versionCode to app.json.
import { readFile, writeFile } from "node:fs/promises";
import { parseReleaseVersion } from "./release-version.mjs";

const [tag] = process.argv.slice(2);
if (!/^android-v/.test(tag ?? "")) throw new Error("Release tag must look like android-vMAJOR.MINOR.PATCH or android-vMAJOR.MINOR.PATCH-beta.N");
const { version, versionCode } = parseReleaseVersion(tag.slice("android-v".length));
const app = JSON.parse(await readFile("app.json", "utf8"));
app.expo.version = version;
app.expo.android ??= {};
app.expo.android.versionCode = versionCode;
await writeFile("app.json", `${JSON.stringify(app, null, 2)}\n`);
console.log(`Configured Android ${version} (versionCode ${versionCode})`);
