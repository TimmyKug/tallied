// https://docs.expo.dev/guides/using-eslint/
const { defineConfig } = require("eslint/config");
const expoConfig = require("eslint-config-expo/flat");

module.exports = defineConfig([
  expoConfig,
  {
    ignores: ["dist/*", "android/*", "ios/*"],
  },
  {
    // React Native text has no HTML entities: apostrophes in <Text> are fine.
    rules: { "react/no-unescaped-entities": "off" },
  },
]);
