import { test } from "node:test";
import assert from "node:assert/strict";
import { isNearOne } from "../lift-display.ts";

// Antti, 23.12.2026: "unusual" will mean the lift's 95% interval excludes 1
// (_relate liftInterval, once released). Until then a lift this close to 1
// is greyed, so it does not read as a finding.
test("a lift within x0.8-1.25 is near one", () => {
  for (const lift of [0.8, 0.95, 1.0, 1.2, 1.25]) assert.equal(isNearOne(lift), true, String(lift));
});

test("a lift outside the band is not", () => {
  for (const lift of [0.5, 0.79, 1.26, 1.71, 2.05]) assert.equal(isNearOne(lift), false, String(lift));
});
