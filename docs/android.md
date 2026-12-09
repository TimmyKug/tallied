# Tallied on Android

## Today: install the web app

Tallied is a Progressive Web App. Open it in Chrome, Vanadium or any Chromium browser and
choose **Install app** (or **Add to home screen**). It opens full screen with its own icon,
and starts instantly because the app shell is cached. Your financial data is never cached
on the phone by the service worker; it is always fetched from your server.

Notifications go through [ntfy](https://ntfy.sh): install the ntfy app (on F-Droid too, and
it works without Google services), subscribe to your topic and add the same topic in
**Settings → Notifications**. Tapping a notification opens the matching page in Tallied.

## The native app

There is a native app for Android (and iOS) in `mobile/`, with everything the web app does,
biometric app lock and a design made for phones. Signed APKs are published as GitHub
Releases and install and update through Obtainium. See [`mobile.md`](mobile.md) for
installing, cutting releases and building for iOS.

Still planned for the app: a share target (send a statement export or receipt from another
app into the importer), a quick-add tile and a home-screen widget.
