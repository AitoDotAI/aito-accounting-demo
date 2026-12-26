import { test } from "node:test";
import assert from "node:assert/strict";
import { isNearOne, liftLabel } from "../lift-display.ts";

// Antti, 23.12.2026: "unusual" will mean the lift's 95% interval excludes 1
// (_relate liftInterval, once released). Until then a lift this close to 1
// is greyed, so it does not read as a finding.
test("a lift within x0.8-1.25 is near one", () => {
  for (const lift of [0.8, 0.95, 1.0, 1.2, 1.25]) assert.equal(isNearOne(lift), true, String(lift));
});

test("a lift outside the band is not", () => {
  for (const lift of [0.5, 0.79, 1.26, 1.71, 2.05]) assert.equal(isNearOne(lift), false, String(lift));
});

// 0.78 is outside the band and shown bold; to one decimal it read "x0.8",
// beside a note saying x0.8 is grey. Two decimals keep the two consistent.
test("a lift is shown to two decimals, so one just outside the band does not read as its edge", () => {
  assert.equal(liftLabel(0.78), "×0.78");
  assert.equal(liftLabel(1.2), "×1.20");
  assert.equal(liftLabel(5.686), "×5.69");
});

// ×0.0040 to two decimals was "×0.00".
test("a very small lift does not read as zero", () => {
  assert.equal(liftLabel(0.004), "×0.0040");
});
