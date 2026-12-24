import { test } from "node:test";
import assert from "node:assert/strict";
import { evaluationRowState } from "../evaluation-row.ts";

// A small tenant has too few rows for Aito to compute some metrics. That is
// the honest state of its data, not a failure, so the Quality → Evaluations
// table shows it as information. An Aito error is still an error.
test("a task Aito could not measure for lack of data is informational", () => {
  const state = evaluationRowState({
    error: "too little data to evaluate: Aito could not compute geomMeanP from 3 test rows",
    too_little_data: true,
  });
  assert.equal(state.kind, "too_little_data");
  assert.ok(!state.text.toLowerCase().startsWith("error"));
  assert.match(state.text, /geomMeanP from 3 test rows/);
});

test("an Aito failure is still an error", () => {
  const state = evaluationRowState({ error: "Aito returned 503" });
  assert.equal(state.kind, "error");
  assert.equal(state.text, "error: Aito returned 503");
});

test("a measured task has no message", () => {
  assert.deepEqual(evaluationRowState({}), { kind: "measured", text: "" });
});
