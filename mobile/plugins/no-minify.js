// Turn off R8 (minify and resource shrinking) for Android release builds. Expo's template
// enables it, but Expo modules warn that R8 can strip what some native types need when they
// cross to JavaScript, so a release build "may fail" in ways a debug build never shows.
// The APK grows by a few MB; in exchange release behaves like what was tested.
const { withGradleProperties } = require("expo/config-plugins");

const OFF = { "android.enableMinifyInReleaseBuilds": "false", "android.enableShrinkResourcesInReleaseBuilds": "false" };

module.exports = function withNoMinify(config) {
  return withGradleProperties(config, (cfg) => {
    for (const [key, value] of Object.entries(OFF)) {
      const item = cfg.modResults.find((p) => p.type === "property" && p.key === key);
      if (item) item.value = value;
      else cfg.modResults.push({ type: "property", key, value });
    }
    return cfg;
  });
};
