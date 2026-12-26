import { test } from "node:test";
import assert from "node:assert/strict";
import { formatLift, liftText } from "../lift-text.ts";

test("under 0.05 a lift keeps two significant digits", () => {
  assert.equal(liftText(0.0052, 1), "0.0052");
  assert.equal(liftText(0.004, 2), "0.0040");
  assert.equal(formatLift(0.0052), "0.0052");
  assert.equal(formatLift(3.4e-6), "0.0000034");
});

test("from 0.05 up the page's own decimals stand", () => {
  assert.equal(liftText(1.3912, 2), "1.39");
  assert.equal(formatLift(0.7), "0.7");
  assert.equal(formatLift(28.29), "28");
  assert.equal(formatLift(0), "0.0");
});
