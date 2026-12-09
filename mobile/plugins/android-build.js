// Android build settings for `expo prebuild` (gradle.properties).
//
// - arm64 only: practically every phone since about 2017. The default also builds 32-bit ARM
//   and two x86 variants (emulators), which made the APK four times the native code.
// - Native libraries compressed in the APK ("legacy packaging"): a much smaller download;
//   Android unpacks them on install, which costs some space on the phone.
// - No R8 (minify and resource shrinking): Expo modules warn that R8 can strip what some
//   native types need when they cross to JavaScript, so a release build "may fail" in ways a
//   debug build never shows. Costs a few MB.
const { withGradleProperties } = require("expo/config-plugins");

const PROPERTIES = {
  reactNativeArchitectures: "arm64-v8a",
  "expo.useLegacyPackaging": "true",
  "android.enableMinifyInReleaseBuilds": "false",
  "android.enableShrinkResourcesInReleaseBuilds": "false",
};

module.exports = function withAndroidBuild(config) {
  return withGradleProperties(config, (cfg) => {
    for (const [key, value] of Object.entries(PROPERTIES)) {
      const item = cfg.modResults.find((p) => p.type === "property" && p.key === key);
      if (item) item.value = value;
      else cfg.modResults.push({ type: "property", key, value });
    }
    return cfg;
  });
};
