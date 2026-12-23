// Browser smoke test: signs in as the demo user and walks the app the way a person does
// (client-side navigation, opening sheets), on a desktop and a phone viewport. Fails on any
// uncaught page error, console error, or a page that renders nothing.
//
//   TALLIED_URL=http://localhost:8000 node e2e/smoke.cjs
//
// Needs the `playwright` package and Chromium (CI installs both; see .github/workflows/ci.yml)
// and a server with the demo data (`tallied demo`).
//
// TALLIED_STATIC_DEMO=1 walks the public demo instead (frontend/src/demo/), served as static
// files: no login, no Import page, addresses behind a #.
const { chromium } = require("playwright");

const base = (process.env.TALLIED_URL ?? "http://localhost:8000").replace(/\/$/, "");
const demo = !!process.env.TALLIED_STATIC_DEMO;
const at = (path) => (demo ? `${base}/#${path}` : `${base}${path}`);
const PAGES = [
  ["Transactions", "/transactions"],
  ["Accounts", "/accounts"],
  ["Budgets", "/budgets"],
  ["Subscriptions", "/subscriptions"],
  ["Duplicates", "/duplicates"],
  ["Reports", "/reports"],
  ["Rules", "/rules"],
  ["Import", "/import"],
  ["Overview", "/"],
].filter(([label]) => !demo || label !== "Import");

async function walk(browser, viewport, problems) {
  const page = await browser.newPage({ viewport });
  const where = () => `${viewport.width}px ${new URL(page.url()).pathname}${new URL(page.url()).hash}`;
  page.on("pageerror", (e) => problems.push(`${where()}: ${e.message}`));
  page.on("console", (m) => m.type() === "error" && problems.push(`${where()}: console: ${m.text()}`));
  try {
    if (demo) {
      await page.goto(at("/"));
    } else {
      await page.goto(at("/login"));
      await page.fill("input[autocomplete=username]", "demo");
      await page.fill("input[type=password]", "demo-password");
      await page.click("button[type=submit]");
      await page.waitForURL(at("/"));
    }

    for (const [label, path] of PAGES) {
      const link = page.getByRole("link", { name: label, exact: true }).locator("visible=true");
      if (await link.count()) await link.first().click();
      else await page.goto(at(path));
      await page.waitForLoadState("networkidle");
      // Pages load their code lazily: wait for content rather than checking once.
      const rendered = await page
        .locator("main")
        .filter({ hasText: /\S/ })
        .waitFor({ timeout: 10000 })
        .then(() => true, () => false);
      if (!rendered) problems.push(`${where()}: ${label} rendered nothing`);
    }

    // Sheets and detail pages, again by clicking.
    await page.getByRole("link", { name: "Transactions", exact: true }).locator("visible=true").first().click();
    await page.locator("main [role=button]").filter({ hasText: /€/ }).first().click({ timeout: 5000 });
    await page.waitForTimeout(300);
    await page.keyboard.press("Escape");
    await page.goto(at("/subscriptions"));
    await page.locator("main button").filter({ hasText: /€/ }).first().click({ timeout: 5000 });
    await page.waitForTimeout(300);
    await page.goto(at("/accounts"));
    await page.locator("main a[href*='/accounts/']").first().click({ timeout: 5000 });
    await page.waitForLoadState("networkidle");
    await page.goto(at("/settings"));
    await page.waitForLoadState("networkidle");
  } catch (e) {
    problems.push(`${where()}: stopped: ${e.message.split("\n")[0]}`);
  }
  await page.close();
}

(async () => {
  const problems = [];
  const browser = await chromium.launch();
  await walk(browser, { width: 1440, height: 900 }, problems);
  await walk(browser, { width: 390, height: 844 }, problems);
  await browser.close();
  if (problems.length) {
    console.error(`Smoke test found ${problems.length} problem(s):\n- ${problems.join("\n- ")}`);
    process.exit(1);
  }
  console.log("Smoke test passed");
})();
