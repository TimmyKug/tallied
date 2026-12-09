import assert from "node:assert/strict";
import { test } from "node:test";
import { parseReleaseVersion, releaseTag } from "./release-version.mjs";

test("versionCode orders betas before the stable release", () => {
  assert.deepEqual(parseReleaseVersion("0.1.1"), { version: "0.1.1", versionCode: 100199, prerelease: false });
  assert.equal(parseReleaseVersion("0.2.0-beta.1").versionCode, 200001);
  assert.ok(parseReleaseVersion("0.2.0-beta.98").versionCode < parseReleaseVersion("0.2.0").versionCode);
  assert.ok(parseReleaseVersion("0.2.0").versionCode < parseReleaseVersion("0.2.1-beta.1").versionCode);
  // 0.1.0 shipped with versionCode 1000 under the first scheme; every new version is higher.
  assert.ok(parseReleaseVersion("0.1.1").versionCode > 1000);
  assert.equal(releaseTag("0.1.1"), "android-v0.1.1");
});

test("parseReleaseVersion rejects malformed versions", () => {
  for (const bad of ["1.0", "v1.0.0", "1.0.0-beta.0", "1.0.0-beta.99", "1.1000.0", "1.0.0-rc.1"]) {
    assert.throws(() => parseReleaseVersion(bad), undefined, bad);
  }
});
