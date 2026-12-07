# Tallied on Android

## Today: install the web app

Tallied is a Progressive Web App. Open it in Chrome, Vanadium or any Chromium browser and
choose **Install app** (or **Add to home screen**). It opens full screen with its own icon,
and starts instantly because the app shell is cached. Your financial data is never cached
on the phone by the service worker; it is always fetched from your server.

Notifications go through [ntfy](https://ntfy.sh): install the ntfy app (on F-Droid too, and
it works without Google services), subscribe to your topic and add the same topic in
**Settings → Notifications**. Tapping a notification opens the matching page in Tallied.

## Planned: a native wrapper

A small Android app is planned as a Trusted Web Activity / WebView shell around your own
server, adding what a PWA cannot do well:

- **Share target**: share a CSV/camt/MT940 export or a receipt from another app straight
  into the Tallied importer.
- **Quick-add tile** and home-screen widget (balance, safe-to-spend until payday).
- **Biometric unlock** before showing the app.
- Server address chosen on first start; no data on the phone besides the session.

It will live in `android/` and be built by CI as a signed APK attached to releases, so it
can be installed with Obtainium or added to an F-Droid repository.
