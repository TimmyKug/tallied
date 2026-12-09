// Usage: node scripts/check-version.mjs [base app.json]
// Run from mobile/. Fails when a merge would make "Release on merge" stop halfway: the
// versions disagree, versionCode doesn't follow the formula, or a new version isn't higher.
import { readFile } from "node:fs/promises";
import { parseReleaseVersion } from "./release-version.mjs";

const [baseAppPath] = process.argv.slice(2);
const readJson = async (path) => JSON.parse(await readFile(path, "utf8"));
const app = await readJson("app.json");
const pkg = await readJson("package.json");
const errors = [];

const version = app.expo?.version;
let expected;
try {
  expected = parseReleaseVersion(version);
} catch (error) {
  errors.push(`app.json version ${version}: ${error.message}`);
}
if (expected && app.expo?.android?.versionCode !== expected.versionCode) {
  errors.push(`app.json android.versionCode is ${app.expo?.android?.versionCode}; version ${version} needs ${expected.versionCode}`);
}
if (pkg.version !== version) errors.push(`package.json version is ${pkg.version}; app.json has ${version}`);

let changed = false;
if (baseAppPath) {
  const base = await readJson(baseAppPath);
  changed = base.expo?.version !== version;
  const baseCode = base.expo?.android?.versionCode;
  if (changed && expected && !(expected.versionCode > baseCode)) {
    errors.push(`versionCode ${expected.versionCode} must be higher than ${baseCode} on the base branch, or Android won't update`);
  }
}

if (errors.length) {
  for (const e of errors) console.error(`::error::${e}`);
  process.exit(1);
}
console.log(`Version ${version} (versionCode ${expected.versionCode})${changed ? " is a new release" : ""}`);
