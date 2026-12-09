// Release signing for `expo prebuild`: the release build is signed with the keystore named by
// the TALLIED_KEYSTORE environment variable (see docs/mobile.md), or left unsigned. It is never
// signed with the debug key, which Expo's template uses by default.
const { withAppBuildGradle } = require("expo/config-plugins");

const RELEASE_CONFIG = `
        release {
            if (System.getenv("TALLIED_KEYSTORE")) {
                storeFile file(System.getenv("TALLIED_KEYSTORE"))
                storePassword System.getenv("TALLIED_KEYSTORE_PASSWORD")
                keyAlias System.getenv("TALLIED_KEY_ALIAS")
                keyPassword System.getenv("TALLIED_KEY_PASSWORD")
            }
        }`;

module.exports = function withReleaseSigning(config) {
  return withAppBuildGradle(config, (cfg) => {
    let src = cfg.modResults.contents;
    if (src.includes('System.getenv("TALLIED_KEYSTORE")')) return cfg;
    const configs = /signingConfigs \{\n(\s+debug \{[^}]*\})/;
    if (!configs.test(src)) throw new Error("release-signing: signingConfigs block not found in app/build.gradle");
    src = src.replace(configs, (m) => m + RELEASE_CONFIG);
    const release = /(buildTypes \{[^]*?release \{[^]*?)signingConfig signingConfigs\.debug/;
    if (!release.test(src)) throw new Error("release-signing: release signingConfig not found in app/build.gradle");
    src = src.replace(release, '$1signingConfig System.getenv("TALLIED_KEYSTORE") ? signingConfigs.release : null');
    cfg.modResults.contents = src;
    return cfg;
  });
};
