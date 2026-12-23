# Tallied's home page

Served at `timothykugler.de/tallied/`: the account's GitHub Pages share the
`timothykugler.de` domain, so this repository's Pages site appears under
`/tallied/`. Plain HTML and CSS, no build step, no third-party requests; only the demo is
built.

- The header comes from the site's `/nav.js` (`data-title`, `data-links`), and the fonts
  from `/fonts/fonts.css`. Both only resolve on the domain. Without them the page
  falls back to system fonts and shows its own links.
- Colours follow the site's `style.css`, in light and dark.
- Screenshots in `img/` are copies of `docs/screenshots/`.

- `demo/` isn't in the repository: it is the real web app (`frontend/`, `pnpm build:demo`)
  answering from the API responses of a `tallied demo` instance, recorded by
  `frontend/demo/record.mjs`. It is read-only, has no server, and its clock stays on the day
  of the recording. `frontend/src/demo/` holds what stands in for the server.

Published by `.github/workflows/pages.yml` on every change to `site/`, `frontend/` or
`backend/` on main. Pages has to be enabled once: Settings → Pages → Source: GitHub Actions.

To preview locally, serve a folder that holds the site repository's `nav.js` and `fonts/`
with this folder as `tallied/`, then open `/tallied/`. For the demo, with a demo instance
running (see the main README):

    cd frontend && pnpm build:demo
    node demo/record.mjs http://localhost:8000 dist-demo/data.json

and serve `dist-demo/` from any folder, or here as `demo/`.
