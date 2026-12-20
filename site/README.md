# Tallied's home page

Served at `timothykugler.de/tallied/`: the account's GitHub Pages share the
`timothykugler.de` domain, so this repository's Pages site appears under
`/tallied/`. Plain HTML and CSS, no build step, no third-party requests.

- The header comes from the site's `/nav.js` (`data-title`, `data-links`), and the fonts
  from `/fonts/fonts.css`. Both only resolve on the domain. Without them the page
  falls back to system fonts and shows its own links.
- Colours follow the site's `style.css`, in light and dark.
- Screenshots in `img/` are copies of `docs/screenshots/`.

Published by `.github/workflows/pages.yml` on every change to `site/` on main. Pages has to
be enabled once: Settings → Pages → Source: GitHub Actions.

To preview locally, serve a folder that holds the site repository's `nav.js` and `fonts/`
with this folder as `tallied/`, then open `/tallied/`.
