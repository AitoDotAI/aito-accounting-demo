import { test } from "node:test";
import assert from "node:assert/strict";
import { relateExample } from "../cfo-relate-example.ts";

test("the example asks about the month on screen", () => {
  const q = relateExample("2025-12", "vendor");
  // December runs to the first of January, across the year.
  assert.deepEqual(q.where.$on[0], { invoice_date: { $gte: "2025-12-01", $lt: "2026-01-01" } });
  assert.deepEqual(q.relate, ["vendor"]);
});

test("the tenant scope is an explicit $and, as src/aito_v2_client.as_conjunction sends it", () => {
  // A multi-key dict in a v2 relate keeps one key and drops the rest
  // (measured on 2.10.3), so an example that showed one would teach the trap.
  const scope = relateExample("2026-03", "vendor").where.$on[1];
  assert.deepEqual(scope, { $and: [
    { customer_id: "CUST-0000" }, { routed: true }, { gl_code: { $not: "1600" } },
  ] });
});

test("an account group has no relate column, so the example falls back to the account", () => {
  assert.deepEqual(relateExample("2026-03", "account_group").relate, ["gl_code"]);
});
