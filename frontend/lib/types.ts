import type { LinkedPrior } from "./linked-priors";

export interface InvoicePrediction {
  invoice_id: string;
  vendor: string;
  vendor_country?: string;
  category?: string;
  description?: string;
  amount: number;
  invoice_date?: string;
  due_days?: number;
  vat_pct?: number;
  approver: string | null;
  approver_confidence: number;
  gl_code: string | null;
  gl_label: string | null;
  gl_confidence: number;
  source: "rule" | "aito" | "review";
  confidence: number;
  gl_alternatives?: Alternative[];
  approver_alternatives?: Alternative[];
}

export interface Alternative {
  value: string;
  display: string;
  confidence: number;
  why?: WhyFactor[];
}

/**
 * Grouped $why factor.
 *  - type: "base"   -> base_p (prior probability for target_value)
 *  - type: "pattern" -> a single conjunction lift. Two parallel arrays:
 *      highlights[] — Aito's per-field highlighted contexts (text fields)
 *      propositions[] — flattened {field, value} list (always populated)
 *    The renderer prefers highlights when present (they include the
 *    full context with <mark> tags around matched tokens) and falls
 *    back to propositions for fields without text highlights.
 */
export interface WhyFactor {
  type?: "base" | "pattern" | "normalizer";
  /** normalizer only: which term (exclusiveness, rowCap, …). */
  name?: string;
  /** normalizer only: its multiplier. Not `value`, which legacy flat
   *  factors already use for a proposition's string value. */
  multiplier?: number;
  lift?: number;
  base_p?: number;
  target_value?: string | null;
  propositions?: WhyProposition[];
  highlights?: WhyHighlight[];
  /** What this lift was smoothed toward (Aito linkedPrior; ADR 0031). Not evidence, not a term in $p. */
  priors?: LinkedPrior[];
  // Legacy flat shape from old precomputed JSON: field/value/lift at top level.
  field?: string;
  value?: string;
}

export interface WhyProposition {
  field: string;
  value: string;
  /** Set when the proposition is not a plain "field is value" (something absent, or "A although B"): the whole sentence. */
  text?: string;
  /** With `text`: every field the sentence mentions. */
  fields?: string[];
}

/** Per-field text highlight from Aito with <mark>...</mark> in the context. */
export interface WhyHighlight {
  field: string;
  /** Full context string for this field, with matched tokens wrapped in <mark>. */
  html: string;
}

export interface InvoiceMetrics {
  automation_rate: number;
  avg_confidence: number;
  total: number;
  rule_count: number;
  aito_count: number;
  review_count: number;
}

export interface InvoicesResponse {
  invoices: InvoicePrediction[];
  metrics: InvoiceMetrics;
}

export interface AitoPanelStat {
  value: string;
  label: string;
}

export interface AitoFlowStep {
  /** Step number shown in the tour badge */
  n: number;
  /** Short description: what does this Aito call produce on the page */
  produces: string;
  /** Aito API call summary, e.g. "_predict gl_code WHERE customer_id, vendor" */
  call: string;
}

export interface AitoPanelConfig {
  operation: string;
  stats: AitoPanelStat[];
  description: string;
  query: string;
  links: { label: string; url: string }[];
  /**
   * The code behind this page, linked from the pane. Required: this repo is
   * a reference implementation, and a pane that shows the Aito query but not
   * the code that runs it leaves the reader one step short. `path` is
   * repo-relative, e.g. "src/matching_service.py".
   */
  source: { label: string; path: string }[];
  /** Optional: ordered narrative of which Aito calls produce which UI parts */
  flow_steps?: AitoFlowStep[];
}
