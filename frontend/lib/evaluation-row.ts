// How one row of Quality → Evaluations is shown when it has no metrics.
//
// A small tenant can have too few rows for Aito to compute a task's metrics
// (the backend flags it `too_little_data`). That is the honest state of the
// data, so it reads as information. An Aito failure is an error, in red.

export interface EvaluationRowStatus {
  error?: string;
  too_little_data?: boolean;
}

export type EvaluationRowState =
  | { kind: "measured"; text: "" }
  | { kind: "too_little_data"; text: string }
  | { kind: "error"; text: string };

export function evaluationRowState(row: EvaluationRowStatus): EvaluationRowState {
  if (row.too_little_data && row.error) {
    // "too little data to evaluate: ..." becomes "Too little data to evaluate: ..."
    return { kind: "too_little_data", text: row.error.charAt(0).toUpperCase() + row.error.slice(1) };
  }
  if (row.error) return { kind: "error", text: `error: ${row.error}` };
  return { kind: "measured", text: "" };
}
