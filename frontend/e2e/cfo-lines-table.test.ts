// The table of lines behind a driver on /cfo, as it rendered against a real
// engine (v2.14.0, 23.12.2026): the vendor repeated on every row and wrapped
// to five lines, and the long flag pushed each line's "what an assistant
// would do" badge off the card. Stubbed /api, built frontend, real Chrome.
//
//   node --test e2e/cfo-lines-table.test.ts

import { test } from "node:test";
import assert from "node:assert/strict";
import { chromium, type Page } from "playwright-core";
import { chromiumPath, serveOut } from "./helpers.ts";

const VENDOR = "Esimerkki Kuljetus Oy";
const driverSet = (key: string) => ({
  rows: [{ key, this_month: 200, previous_month: 100, change: 100, unusual: null }],
  too_few_invoices: false, min_invoices: null, lift_unavailable: null,
});
const REPORT = {
  customer_id: "CUST-0001", month: "2025-12", default_month_basis: null, months_available: ["2025-12"],
  spend: { spend: 200, capex: 0, invoices: 2,
    previous_month: { month: "2025-11", spend: 100, change: 100 },
    year_earlier: { month: "2024-12", spend: null, change: null } },
  history: [], forecast: { method: "seasonal-naive", months: [], reason: "too little history" },
  drivers: { account_group: driverSet("External services"), gl_code: driverSet("4600"),
    vendor: driverSet(VENDOR), cost_centre: driverSet("CC-400") },
  duplicates: [], duplicates_at_stake: 0, pending: { invoices: 0, amount: 0 },
};
// The shape /api/cfo/lines answered with on the real engine; the values are made up.
const FLAG = {
  title: "GL code mismatch — uses 5100 (Toimitilakulut), expected 4600 (Rahti- ja kuljetuskulut)",
  description: "Most of this customer's invoices from this vendor use GL 4600.",
  category: "gl_mismatch", why_value: "4600", why_p: 0.96,
  why: [{ type: "base", base_p: 0.17, target_value: "4600" },
    { type: "pattern", lift: 5.7, propositions: [{ field: "vendor", value: VENDOR }],
      highlights: [{ field: "vendor", html: `<mark>${VENDOR}</mark>` }], priors: [] }],
};
const line = (n: number, gl: string) => ({ invoice_id: `CUST-0001-INV-00000${n}`, invoice_date: "2025-12-16",
  amount: 19513, vendor: VENDOR, gl_code: gl });
const LINES = {
  customer_id: "CUST-0001", month: "2025-12", field: "vendor", key: VENDOR, checked: 2, total_lines: 2, duplicates: [],
  lines: [
    { line: line(1, "4600"), flag: null, overridden: false, assistant: null },
    { line: line(2, "5100"), flag: FLAG, overridden: false,
      assistant: { mode: "act", because: "Aito expects 4600 at 96%" } },
  ],
  at_stake: { euros: 19513, invoice_ids: ["CUST-0001-INV-000002"] },
  assistant_summary: { act: { lines: 1, euros: 19513 }, propose: { lines: 0, euros: 0 },
    person: { lines: 0, euros: 0 }, quiet: { lines: 0, euros: 0 } },
  assistant_bars: { gl_autofill: 0.85, review: 0.5 },
};

async function withLines(width: number, check: (page: Page) => Promise<void>) {
  const server = serveOut().listen(0);
  const port = (server.address() as { port: number }).port;
  const browser = await chromium.launch({ executablePath: chromiumPath() });
  try {
    const page = await browser.newPage({ viewport: { width, height: 900 } });
    await page.route("**/api/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      const body = path === "/api/cfo/report" ? REPORT : path === "/api/cfo/lines" ? LINES
        : path === "/api/cfo/margin" ? { available: false, reason: "needs step-2 data" }
        : path === "/api/customers" ? { customers: [] } : {};
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    });
    await page.goto(`http://localhost:${port}/cfo/?customer_id=CUST-0001`);
    await page.getByText(VENDOR).first().click();
    await page.getByText("at stake if nobody looks").waitFor({ timeout: 10000 });
    await check(page);
  } finally { await browser.close(); server.close(); }
}

const linesCard = (page: Page) => page.locator(".card", { hasText: "at stake if nobody looks" });

test("the lines behind a vendor do not repeat the vendor on every row", async () => {
  await withLines(1440, async (page) => {
    const cells = linesCard(page).locator("tbody td", { hasText: VENDOR });
    assert.equal(await cells.count(), 0);
  });
});

test("a flagged line's assistant badge stays inside the card at 1440 px", async () => {
  await withLines(1440, async (page) => {
    const card = await linesCard(page).boundingBox();
    const badge = await linesCard(page).locator("tbody").getByText("Would fix on its own").boundingBox();
    assert.ok(card && badge, "card or badge not rendered");
    assert.ok(badge.x + badge.width <= card.x + card.width, `badge ends at ${badge.x + badge.width}, card at ${card.x + card.width}`);
  });
});

test("a flagged line's ? opens its $why", async () => {
  await withLines(1440, async (page) => {
    await linesCard(page).getByTitle("Why this prediction?").click();
    await page.getByText("Why GL 4600?").waitFor({ timeout: 5000 });
  });
});

test("at 390 px the lines stack, with no sideways scroll and the badge inside the card", async () => {
  await withLines(390, async (page) => {
    const scroll = await linesCard(page).locator("table").evaluate((t) => {
      const box = t.parentElement as HTMLElement;
      return { scroll: box.scrollWidth, client: box.clientWidth };
    });
    assert.ok(scroll.scroll <= scroll.client, `the table scrolls sideways: ${scroll.scroll} > ${scroll.client}`);
    const card = await linesCard(page).boundingBox();
    const badge = await linesCard(page).locator("tbody").getByText("Would fix on its own").boundingBox();
    assert.ok(card && badge, "card or badge not rendered");
    assert.ok(badge.x + badge.width <= card.x + card.width, `badge ends at ${badge.x + badge.width}, card at ${card.x + card.width}`);
    // Each value keeps its label when the header row is gone.
    await linesCard(page).locator("tbody").getByText("Check", { exact: true }).first().waitFor({ timeout: 2000 });
  });
});

test("above 640 px the per-value labels are not rendered, so a screen reader reads each row once", async () => {
  // display:none also leaves them out of the accessibility tree; on a phone
  // they are shown, and are then the only labels, the header row being hidden.
  await withLines(1440, async (page) => {
    const labels = linesCard(page).locator("tbody .stack-label");
    assert.ok(await labels.count() > 0, "no labels rendered at all");
    for (const label of await labels.all()) assert.equal(await label.isVisible(), false);
    const tree = await linesCard(page).locator("tbody").ariaSnapshot();
    assert.ok(!/\bInvoice\b/.test(tree), `labels in the accessibility tree: ${tree}`);
  });
});
