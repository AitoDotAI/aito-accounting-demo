// What /cfo shows when the lines behind a driver cannot be loaded, and what
// its notes promise about the rows on screen.
//
// The page dropped the failure: "Checking lines…" appeared, then the card
// vanished, and the presenter could not tell a failure from "no lines".
// The built frontend runs in a real Chrome with every /api call stubbed.
//
//   node --test e2e/cfo-lines.test.ts

import { test } from "node:test";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";
import { chromiumPath, serveOut } from "./helpers.ts";

const driverSet = (key: string) => ({
  rows: [{ key, this_month: 200, previous_month: 100, change: 100, unusual: null }],
  too_few_invoices: false, min_invoices: null, lift_unavailable: null,
});

const REPORT = {
  customer_id: "CUST-0001", month: "2025-12", months_available: ["2025-11", "2025-12"],
  spend: { spend: 200, capex: 0, invoices: 2,
    previous_month: { month: "2025-11", spend: 100, change: 100 },
    year_earlier: { month: "2024-12", spend: null, change: null } },
  history: [], forecast: { method: "seasonal-naive", months: [], reason: "too little history" },
  drivers: { account_group: driverSet("External services"), gl_code: driverSet("5400"),
    vendor: driverSet("Uusi Toimittaja Oy"), cost_centre: driverSet("CC-400") },
  duplicates: [], duplicates_at_stake: 0, pending: { invoices: 0, amount: 0 },
};

type LinesAnswer = { status: number; contentType: string; body: string };

/** Opens /cfo with every /api call stubbed, clicks the vendor, and returns the page text. */
async function clickVendorWith(lines: LinesAnswer): Promise<string> {
  const server = serveOut().listen(0);
  const port = (server.address() as { port: number }).port;
  const browser = await chromium.launch({ executablePath: chromiumPath() });
  try {
    const page = await browser.newPage();
    await page.route("**/api/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path === "/api/cfo/lines") { await route.fulfill(lines); return; }
      const body = path === "/api/cfo/report" ? REPORT
        : path === "/api/cfo/margin" ? { available: false, reason: "needs step-2 data" }
        : path === "/api/customers" ? { customers: [] } : {};
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    });
    await page.goto(`http://localhost:${port}/cfo/?customer_id=CUST-0001`);
    await page.getByText("Uusi Toimittaja Oy").click();
    await page.getByText("The lines could not be loaded", { exact: false }).waitFor({ timeout: 10000 });
    return await page.innerText("body");
  } finally { await browser.close(); server.close(); }
}

test("a failed lines request says so instead of leaving nothing", async () => {
  const text = await clickVendorWith({ status: 500, contentType: "text/plain", body: "Internal Server Error" });

  assert.ok(text.includes("Lines behind Uusi Toimittaja Oy"));
  assert.ok(!text.includes("Checking lines…"));
});

test("the backend's own error answer names the driver and its reason", async () => {
  const text = await clickVendorWith({ status: 200, contentType: "application/json",
    body: JSON.stringify({ error: "Aito is not reachable" }) });

  assert.ok(text.includes("Lines behind Uusi Toimittaja Oy"));
  assert.ok(text.includes("Aito is not reachable"));
  assert.ok(!text.includes("undefined"), "a field of the error answer was rendered as a report");
});

test("the drivers note describes only the rows that are there", async () => {
  // One driver and no "all others" row: the note must not promise one.
  const server = serveOut().listen(0);
  const port = (server.address() as { port: number }).port;
  const browser = await chromium.launch({ executablePath: chromiumPath() });
  try {
    const page = await browser.newPage();
    await page.route("**/api/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      const body = path === "/api/cfo/report" ? REPORT
        : path === "/api/cfo/margin" ? { available: false, reason: "needs step-2 data" }
        : path === "/api/customers" ? { customers: [] } : {};
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    });
    await page.goto(`http://localhost:${port}/cfo/?customer_id=CUST-0001`);
    await page.getByText("Uusi Toimittaja Oy").waitFor({ timeout: 10000 });
    const text = await page.innerText("body");

    assert.ok(text.includes("All are shown."), "no 'All are shown.' with no others row");
    assert.ok(!text.includes("summed in one row"));
    assert.ok(!text.includes("Revenue, margin"), "the spend note denies the margin card below it");
  } finally { await browser.close(); server.close(); }
});

test("a lift close to 1 is greyed and a large one is not", async () => {
  // Antti, 23.12.2026: until _relate's liftInterval decides "unusual",
  // a lift within x0.8-1.25 must not read as a finding.
  const vendorRows = {
    rows: [
      { key: "Tavallinen Oy", this_month: 300, previous_month: 100, change: 200,
        unusual: { lift: 1.1, in_month: 30, invoices_in_month: 271 } },
      { key: "Uusi Toimittaja Oy", this_month: 150, previous_month: 50, change: 100,
        unusual: { lift: 2.4, in_month: 9, invoices_in_month: 271 } },
    ],
    too_few_invoices: false, min_invoices: null, lift_unavailable: null,
  };
  const report = { ...REPORT, drivers: { ...REPORT.drivers, vendor: vendorRows } };
  const server = serveOut().listen(0);
  const port = (server.address() as { port: number }).port;
  const browser = await chromium.launch({ executablePath: chromiumPath() });
  try {
    const page = await browser.newPage();
    await page.route("**/api/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      const body = path === "/api/cfo/report" ? report
        : path === "/api/cfo/margin" ? { available: false, reason: "needs step-2 data" }
        : path === "/api/customers" ? { customers: [] } : {};
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    });
    await page.goto(`http://localhost:${port}/cfo/?customer_id=CUST-0001`);
    const near = page.getByText("×1.10", { exact: true });
    const far = page.getByText("×2.40", { exact: true });
    await far.waitFor({ timeout: 10000 });

    assert.equal(await near.getAttribute("data-near-one"), "true");
    assert.equal(await far.getAttribute("data-near-one"), "false");
    assert.ok((await page.innerText("body")).includes("too close to 1"), "the page does not say why some lifts are grey");
  } finally { await browser.close(); server.close(); }
});
