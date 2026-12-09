# The Tallied app (Android and iOS)

`mobile/` is a native app for Android and iOS, built with Expo (React Native) and
TypeScript. It talks to your own Tallied server over the same API as the web app and does
everything the web app does: overview, transactions (search, bulk edit, splits, rules from a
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
opens and after a minute in the background.

## Installing on Android with Obtainium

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

```bash
git tag android-v0.1.0
```

```bash
git push origin android-v0.1.0
```

Or run **Actions → Android release → Run workflow** with a version; that tags the current
commit. The workflow (`.github/workflows/android-release.yml`) type-checks and tests the app,
sets the version in `app.json`, runs `expo prebuild` and Gradle `assembleRelease`, and
publishes the release `android-v<version>` with `tallied-<version>.apk`.

The Android `versionCode` comes from the version: `major * 1000000 + minor * 1000 + patch`
(0.2.1 → 2001), so every new version installs as an update. Versions only go up.

Pull requests that touch `mobile/` run `.github/workflows/mobile.yml`: type-check, lint,
unit tests and an unsigned release APK (as a build artifact, to catch native breakage).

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
`src/components/ui.tsx` the design system (colours from the web app's `index.css`),
`src/lib/` the API client, auth, queries and formatting helpers (with `node --test` tests).
