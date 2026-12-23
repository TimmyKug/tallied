# The Tallied app (Android and iOS)

`mobile/` is a native app for Android and iOS, built with Expo (React Native) and
TypeScript. It talks to your own Tallied server over the same API as the web app and does
everything the web app does: overview, transactions (search, bulk edit, splits, refunds, rules from a
transaction), accounts and depots, budgets and savings goals, subscriptions and
cancellation letters, reports with money flow and forecast, rules, statement import, bank
sync over FinTS (with TAN and app approval), notifications, and all settings.

Like the server, the app only **reads** from banks; there is no code path that moves money.

## Signing in

On first start the app asks for your server's address (`https://tallied.example.org`),
then your username and password. It signs in once, creates an API token named
“Tallied app · <phone model>” and keeps only that token, in the phone's secure storage
(Android Keystore / iOS Keychain). The password is not stored. **Sign out** deletes the token
on the server; you can also revoke it under **Settings → API & assistants**.

Optional **App lock** (Settings) asks for your fingerprint, face or device PIN when the app
opens and after a minute in the background. Unlocking returns to the screen you were on;
only when the phone has closed the app in the meantime does it start on the overview.

## Installing on Android with Obtainium

The APK is for 64-bit ARM phones (`arm64-v8a`: practically every phone since about 2017).

Releases are signed APKs attached to GitHub Releases, so
[Obtainium](https://github.com/ImranR98/Obtainium) can install them and keep them updated.

1. Install Obtainium (from its GitHub releases, F-Droid or IzzyOnDroid).
2. **Add app** → App source URL: `https://github.com/TimmyKug/tallied`.
3. Under the GitHub source options set:
   - **Filter release titles/tags by regular expression**: `^android-v`
     (the repository also has server releases)
   - **Filter APKs by regular expression**: `tallied-.*\.apk$`
4. **Add**, then **Install**. Obtainium checks for new versions and offers updates.

Every release also carries a `.sha256` file next to the APK.

## Cutting a release

### Once: the signing key

Android only installs updates signed with the same key, so create one key and keep it safe
(a password manager plus an offline backup). **Never commit it.**

```bash
keytool -genkeypair -v -keystore tallied-release.jks -alias tallied -keyalg RSA -keysize 4096 -validity 10000
```

Then add three repository secrets and one variable (GitHub → Settings → Secrets and
variables → Actions):

| Secret or variable | Value |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | the keystore, base64: `base64 -w0 tallied-release.jks` (macOS: `base64 -i tallied-release.jks`) |
| `ANDROID_KEYSTORE_PASSWORD` | the keystore password |
| `ANDROID_KEY_ALIAS` (a **variable**, not secret) | `tallied` (the `-alias` above) |
| `ANDROID_KEY_PASSWORD` | the key password: the same as the keystore password for keystores made by current keytool (PKCS12) |

The release workflow stops with an error if any of these is missing; it never falls back to
a debug key, and it checks the finished APK is not debug-signed.

### Each release

Releases happen on merge: a pull request that changes the version releases it once merged.

1. Set the new version in `mobile/app.json` (`expo.version` and `expo.android.versionCode`)
   and in `mobile/package.json`. `node scripts/check-version.mjs` (in `mobile/`) prints the
   `versionCode` a version needs.
2. Open the pull request. The **Mobile** workflow checks the version: both files agree, the
   `versionCode` follows the formula, it is higher than on `main`, and the tag doesn't exist yet.
3. Merge. **Release on merge** (`.github/workflows/release-on-merge.yml`) tags the merge
   commit `android-v<version>` and calls **Android release**, which type-checks, lints and
   tests the app, runs `expo prebuild` and Gradle `assembleRelease`, and publishes
   `tallied-<version>.apk` with a `.sha256` file.

- `X.Y.Z` is a release, `X.Y.Z-beta.N` a prerelease (Obtainium installs those only with
  **Include prereleases** on). Betas use the same package and key, so they update the
  installed app in place.
- `versionCode = (X * 1,000,000 + Y * 1,000 + Z) * 100 + N`, with `N` the beta number
  (1–98) or 99 for a release, so betas sort before their release (0.2.0-beta.1 → 200001,
  0.2.0 → 200099). Android only installs a higher `versionCode`, so versions only go up.
  The rules live in `mobile/scripts/release-version.mjs`.
- Pushing a tag such as `android-v0.2.0` by hand, or running **Actions → Android release**
  with an existing tag, builds a release too, e.g. to retry a failed one.

Every pull request that touches `mobile/` also builds an unsigned release APK (as a build
artifact) to catch native breakage.

## iOS

The same code runs on iOS, but Apple only installs signed apps, which needs a Mac or a
build service and usually an Apple Developer account. Options, from simplest:

- **EAS Build** (Expo's build service): `npx eas-cli build -p ios`. It manages the
  certificates; with a paid Apple Developer account (99 USD/year) the build can go to
  **TestFlight** (`eas submit -p ios`) for installs on your own and family devices.
- **A Mac with Xcode**: `cd mobile && npx expo prebuild -p ios && npx expo run:ios --device`.
  A free Apple ID works, but the app expires after 7 days and has to be reinstalled.
- **AltStore / SideStore**: sideload an `.ipa` and re-sign it automatically every 7 days with
  a free Apple ID.

There is no iOS release workflow yet; add one once there is an Apple account to sign with.

## Developing

```bash
cd mobile && pnpm install
```

```bash
pnpm start
```

Open it in Expo Go, or build a development client with `npx expo run:android`. Checks:
`pnpm typecheck && pnpm lint && pnpm test`. `pnpm web` runs the app in a browser, which is
handy for quick layout checks against a local server (start it with
`TALLIED_COOKIE_SECURE=false` for plain-HTTP sign-in).

A local release build without signing secrets is unsigned (not installable); with
`TALLIED_KEYSTORE`, `TALLIED_KEYSTORE_PASSWORD`, `TALLIED_KEY_ALIAS` and `TALLIED_KEY_PASSWORD`
set it is signed with that key (`mobile/plugins/release-signing.js`).

Layout: `src/app/` holds the screens (expo-router: `(tabs)/` for Overview, Transactions,
Budgets, Reports and More; `settings/`, `accounts/`, `subscriptions/`, `rules/`, `tx/`),
`src/components/ui.tsx` the design system, `src/lib/` the API client, auth, queries and
formatting helpers (with `node --test` tests), and `modules/system-colors` a small native
module that reads Android's wallpaper colour.

Design: the app follows [Material 3](https://m3.material.io) on Android and iOS. Tokens live
in `src/lib/theme.tsx`: a Material colour scheme generated from a seed colour (Tallied's teal,
or the wallpaper colour on Android 12+, which users can turn off under Settings → Appearance →
Colours), the system font on the Material type scale, and Material's corner radii. Screens use
the components in `ui.tsx` (buttons, fields, lists, chips, sheets…) rather than their own
styling. On iOS the components switch to the platform's own switch, alert, navigation bar and
row chevrons.
