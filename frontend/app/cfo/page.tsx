"use client";

import { useRef, useState } from "react";
import Nav from "@/components/shell/Nav";
import TopBar from "@/components/shell/TopBar";
import AitoPanel from "@/components/shell/AitoPanel";
import ErrorState from "@/components/shell/ErrorState";
import WhyTooltip from "@/components/prediction/WhyTooltip";
import { useCustomer } from "@/lib/customer-context";
import { useCustomerEffect } from "@/lib/use-customer-effect";
import { apiFetch, fmtAmount } from "@/lib/api";
import { glLabel } from "@/lib/gl-labels";
import { relateExample } from "@/lib/cfo-relate-example";
import { isNearOne, liftLabel, NEAR_ONE } from "@/lib/lift-display";
import type { AitoPanelConfig, WhyFactor } from "@/lib/types";

// The CFO view (ADR 0033): the month's spend, where it is heading, why it
// moved, the lines behind it, and what is at stake. Every card says what
// kind of answer it shows: a sum, an arithmetic range, or Aito.

const PANEL: AitoPanelConfig = {
  source: [
    { label: "Report", path: "src/cfo_report.py" },
    { label: "Unusual this month", path: "src/unusual_this_month.py" },
    { label: "This page", path: "frontend/app/cfo/page.tsx" },
  ],
  operation: "_relate",
  stats: [
    { value: "_relate", label: "Why it moved" },
    { value: "_predict", label: "Lines" },
    { value: "Sums", label: "The number" },
    { value: "0", label: "Models / tenant" },
  ],
  description:
    'The euros are plain sums. Aito adds what a sum cannot: <code style="font-size:11px;color:var(--aito-accent)">_relate</code> ' +
    "says which vendors, accounts and cost centres are unusual in this month for this tenant, and " +
    '<code style="font-size:11px;color:var(--aito-accent)">$why</code> explains each flagged line.',
  // Replaced per render with the month and tab on screen (panelFor).
  query: "",
  // The lift needs the v2 API (cfo_report.LIFT_NEEDS_V2), so the v2 reference.
  links: [{ label: "API reference: relate", url: "https://aito.ai/docs/api/v2/query-types/#relate" }],
  flow_steps: [
    { n: 1, produces: "The month's spend", call: "Sum of the tenant's invoices (no Aito query)" },
    { n: 2, produces: "Where it is heading", call: "Seasonal-naive range from the tenant's history (no Aito query)" },
    { n: 3, produces: "Unusual this month", call: "relate WHERE $on [month, the tenant's booked invoices]" },
    { n: 4, produces: "Flags and $why per line", call: "_predict gl_code / approver per line" },
  ],
};

/** The panel with the example query for the month and tab on screen. */
function panelFor(month: string | null, field: string): AitoPanelConfig {
  // Before the report loads, an example month: the demo script's.
  return { ...PANEL, query: JSON.stringify(relateExample(month ?? "2025-12", field), null, 2) };
}

type DriverField = "account_group" | "gl_code" | "vendor" | "cost_centre";
const FIELD_LABELS: Record<DriverField, string> = {
  account_group: "Account group", gl_code: "Account", vendor: "Vendor", cost_centre: "Cost centre",
};

interface Unusual { lift: number; in_month: number; invoices_in_month: number }
/** `key` is null on the "all others" row, which carries the drivers beyond the largest. */
interface Driver {
  key: string | null; others?: number; this_month: number; previous_month: number; change: number;
  unusual: Unusual | null;
}
interface DriverSet { rows: Driver[]; too_few_invoices: boolean; min_invoices: number | null; lift_unavailable: string | null }
/** `change` is null before the tenant's history starts: no data, not zero spend. */
interface Versus { month: string; spend: number | null; change: number | null }
interface Report {
  month: string | null;
  /** Why this month was opened when none was picked (src/cfo_report.default_month). */
  default_month_basis?: string | null;
  months_available: string[];
  spend: { spend: number; capex: number; invoices: number; previous_month: Versus; year_earlier: Versus };
  history: { month: string; spend: number }[];
  forecast: { method: string; months: { month: string; point: number; low: number; high: number }[]; reason?: string };
  drivers: Record<DriverField, DriverSet>;
  duplicates_at_stake: number;
  pending: { invoices: number; amount: number };
  error?: string;
}
/** The margin card (src/margin_report.py): a number only when the step-2 books are loaded. */
interface Margin {
  available: boolean; reason?: string; month?: string;
  rolling_3m_pct?: number; range_low_pct?: number; range_high_pct?: number; basis?: string;
  months?: { month: string; revenue: number; costs: number; margin_pct: number | null }[];
}
interface Flag { title: string; description: string; why: WhyFactor[]; why_value: string | null; why_p: number | null }
type Mode = "act" | "propose" | "person" | "quiet";
/** What an assistant would do with the line, by the demo's existing thresholds (src/assistant_modes.py). */
interface AssistantMode { mode: Mode; because: string }
interface CheckedLine {
  line: { invoice_id: string; invoice_date: string; amount: number; vendor: string; gl_code: string };
  flag: Flag | null;
  overridden: boolean;
  assistant: AssistantMode | null;
}
interface Lines {
  key: string; field: DriverField; lines: CheckedLine[]; checked: number; total_lines: number;
  at_stake: { euros: number; invoice_ids: string[] };
  assistant_summary: Record<Mode, { lines: number; euros: number }>;
  assistant_bars: { gl_autofill: number; review: number };
  error?: string;
}

const MODE_LABELS: Record<Mode, string> = {
  act: "Would fix on its own",
  propose: "Would propose",
  person: "Always a person",
  quiet: "Stays quiet",
};
const MODE_BADGE: Record<Mode, string> = {
  act: "badge badge-green", propose: "badge badge-gold", person: "badge badge-red", quiet: "badge",
};

// Amounts and dates never wrap: "+€156 936,16" split over two lines on a phone.
const MONO = { fontFamily: "'IBM Plex Mono', monospace", whiteSpace: "nowrap" as const };
// Room between the columns of the lines table.
const CELL = { padding: "6px 12px 6px 0", verticalAlign: "middle" as const };
const KIND_STYLE = { fontSize: 10.5, color: "var(--text3)", fontStyle: "italic" as const };

function signed(n: number | null) {
  if (n === null) return "no data";
  return `${n >= 0 ? "+" : "−"}${fmtAmount(Math.abs(n))}`;
}

function driverLabel(field: DriverField, key: string | null, others?: number) {
  if (key === null) return `All others (${others ?? 0})`;
  return field === "gl_code" ? `${key} ${glLabel(key)}` : key;
}

export default function CfoPage() {
  const { customerId } = useCustomer();
  // The month picked, and for which tenant: a month picked for one tenant
  // is not meaningful for the next, so it lapses on a switch.
  const [picked, setPicked] = useState<{ customer: string; month: string } | null>(null);
  const month = picked?.customer === customerId ? picked.month : null;
  const customerRef = useRef(customerId);
  customerRef.current = customerId;
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<Error | null>(null);
  // The backend's own error answer ({error}): it has none of a report's
  // fields, so it is kept apart rather than rendered as a report.
  const [reportError, setReportError] = useState<string | null>(null);
  const [field, setField] = useState<DriverField>("vendor");
  const [lines, setLines] = useState<Lines | null>(null);
  const [linesLoading, setLinesLoading] = useState(false);
  // Why a driver's lines are missing: the backend's {error} answer or a failed
  // request. Either way the card says so, rather than vanishing.
  const [linesError, setLinesError] = useState<{ key: string; text: string } | null>(null);
  const [margin, setMargin] = useState<Margin | null>(null);

  // The margin card follows the report's month; it needs the step-2 books.
  useCustomerEffect(() => {
    let current = true;
    setMargin(null);
    if (!report?.month) return;
    apiFetch<Margin>(`/api/cfo/margin?customer_id=${encodeURIComponent(customerId)}&month=${report.month}`)
      .then((d) => { if (current) setMargin(d); })
      .catch(() => { if (current) setMargin({ available: false, reason: "the margin could not be loaded" }); });
    return () => { current = false; };
  }, [customerId, report?.month]);

  useCustomerEffect(() => {
    let current = true;
    setReport(null); setError(null); setReportError(null); setLines(null); setLinesError(null);
    const query = month ? `&month=${month}` : "";
    apiFetch<Report>(`/api/cfo/report?customer_id=${encodeURIComponent(customerId)}${query}`)
      .then((d) => {
        if (!current) return;
        if (d.error) setReportError(d.error);
        else setReport(d);
      })
      .catch((e) => { if (current) setError(e); });
    return () => { current = false; };
  }, [customerId, month]);

  const openDriver = (key: string) => {
    if (!report?.month) return;
    setLinesLoading(true); setLines(null); setLinesError(null);
    const forCustomer = customerId;
    const failed = (text: string) => setLinesError({ key: driverLabel(field, key), text });
    apiFetch<Lines>(`/api/cfo/lines?customer_id=${encodeURIComponent(customerId)}&month=${report.month}` +
      `&field=${field}&key=${encodeURIComponent(key)}`)
      .then((d) => {
        if (customerRef.current !== forCustomer) return;
        if (d.error) failed(d.error);
        else setLines(d);
      })
      .catch((err) => {
        if (customerRef.current === forCustomer) failed(err instanceof Error ? err.message : String(err));
      })
      .finally(() => setLinesLoading(false));
  };

  const s = report?.spend;
  const drivers = report?.drivers?.[field];
  // The lines behind a vendor are all that vendor's: a vendor column would repeat it.
  const showVendor = lines?.field !== "vendor";

  return (
    <>
      <Nav />
      <div className="main">
        <TopBar
          breadcrumb="CFO office"
          title="Spend: why it moved"
          subtitle={report?.month ? `Operating spend · ${report.month} · ${s?.invoices ?? 0} invoices`
            : error ? "Backend not reachable" : reportError ? "No report" : "Loading…"}
          live={!!report}
          actions={report && report.months_available.length > 0 ? (
            <select className="btn btn-outline" value={report.month ?? ""} onChange={(e) => setPicked({ customer: customerId, month: e.target.value })}
                    aria-label="Month">
              {[...report.months_available].reverse().map((m) => <option key={m} value={m}>{m}</option>)}
            </select>
          ) : undefined}
        />
        <div className="content">
          {error && <ErrorState error={error} />}
          {reportError && <div className="card" style={{ padding: 16, color: "var(--red)" }}>{reportError}</div>}

          {/* 1. The number */}
          <div className="metrics">
            <div className="metric highlight">
              <div className="metric-label">Operating spend</div>
              <div className="metric-value" style={{ whiteSpace: "nowrap", fontSize: 22 }}>{s ? fmtAmount(s.spend) : "--"}</div>
            </div>
            <div className="metric">
              <div className="metric-label">vs {s?.previous_month.month ?? "last month"}</div>
              <div className="metric-value" style={{ whiteSpace: "nowrap", fontSize: 22 }}>{s ? signed(s.previous_month.change) : "--"}</div>
            </div>
            <div className="metric">
              <div className="metric-label">vs {s?.year_earlier.month ?? "a year earlier"}</div>
              <div className="metric-value" style={{ whiteSpace: "nowrap", fontSize: 22 }}>{s ? signed(s.year_earlier.change) : "--"}</div>
            </div>
            <div className="metric">
              <div className="metric-label">Capex (account 1600, not spend)</div>
              <div className="metric-value" style={{ whiteSpace: "nowrap", fontSize: 22 }}>{s ? fmtAmount(s.capex) : "--"}</div>
            </div>
          </div>
          <div style={KIND_STYLE}>
            {report?.default_month_basis && <>Opened on {report.month}, {report.default_month_basis}. </>}
            Sums of the tenant&apos;s booked invoices. Revenue and cash are not in this data.
            {report?.pending && report.pending.invoices > 0 && (
              <> {report.pending.invoices} invoices ({fmtAmount(report.pending.amount)}) are waiting for coding and are not in spend yet.</>
            )}
          </div>

          {/* Margin: a number only once the step-2 books are loaded */}
          {margin && (
            <div className="card" style={{ padding: "12px 16px" }}>
              <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text3)", textTransform: "uppercase", letterSpacing: ".5px" }}>
                Margin, rolling 3 months
              </div>
              {margin.available ? (
                <>
                  <div style={{ display: "flex", alignItems: "baseline", gap: 10, marginTop: 4, flexWrap: "wrap" }}>
                    <span style={{ fontSize: 22, fontWeight: 600, fontFamily: "'IBM Plex Mono', monospace" }}>{margin.rolling_3m_pct}%</span>
                    <span style={{ fontSize: 12, color: "var(--text2)" }}>
                      months range {margin.range_low_pct}% – {margin.range_high_pct}%:{" "}
                      {(margin.months ?? []).map((m) => `${m.month} ${m.margin_pct === null ? "no sales" : `${m.margin_pct}%`}`).join(" · ")}
                    </span>
                  </div>
                  <div style={KIND_STYLE}>{margin.basis}.</div>
                </>
              ) : (
                <div style={{ ...KIND_STYLE, marginTop: 4 }}>Not shown: {margin.reason}.</div>
              )}
            </div>
          )}

          {/* 2. Where it is heading */}
          <div className="card">
            <div className="card-header">
              <span className="card-title">Where it is heading</span>
              <span className="card-hint">Arithmetic from this tenant&apos;s own history (seasonal-naive), not an Aito prediction</span>
            </div>
            <div style={{ padding: "12px 16px", fontSize: 12.5 }}>
              {report?.forecast?.months.length ? (
                <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse" }}>
                  <thead><tr style={{ color: "var(--text3)", textAlign: "left" }}>
                    <th style={{ paddingRight: 16 }}>Month</th><th style={{ paddingRight: 16 }}>Likely</th><th>Range (10th–90th percentile)</th>
                  </tr></thead>
                  <tbody>
                    {report.forecast.months.map((f) => (
                      <tr key={f.month}>
                        <td style={{ whiteSpace: "nowrap", paddingRight: 16 }}>{f.month}</td>
                        <td style={{ ...MONO, paddingRight: 16 }}>{fmtAmount(f.point)}</td>
                        <td style={{ ...MONO, color: "var(--text2)" }}>
                          {fmtAmount(f.low)} – {fmtAmount(f.high)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              ) : (
                <span style={{ color: "var(--text3)" }}>{report?.forecast?.reason ?? "…"}</span>
              )}
            </div>
          </div>

          {/* 3. Why it moved */}
          <div className="card">
            {/* Wraps on a phone: the title and four tabs do not fit on one line. */}
            <div className="card-header" style={{ flexWrap: "wrap", gap: 8 }}>
              <span className="card-title">Why it moved since {s?.previous_month.month ?? "last month"}</span>
              <span style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {(Object.keys(FIELD_LABELS) as DriverField[]).map((f) => (
                  <button key={f} className={`btn ${f === field ? "btn-primary" : "btn-outline"}`}
                          onClick={() => { setField(f); setLines(null); setLinesError(null); }}>
                    {FIELD_LABELS[f]}
                  </button>
                ))}
              </span>
            </div>
            <div style={{ padding: "8px 16px", ...KIND_STYLE }}>
              Ranked by the euro change, a sum: all {FIELD_LABELS[field].toLowerCase()}s together add up to the
              month&apos;s change.{" "}
              {drivers?.rows.some((d) => d.key === null)
                ? `The ${drivers.rows.filter((d) => d.key !== null).length} largest are shown, and the others are summed in one row.`
                : "All are shown."}{" "}
              &ldquo;Unusual&rdquo; is Aito <code>_relate</code>: how much more often this appears in this month
              than in the tenant&apos;s other months. It counts invoices, not euros. A lift between
              ×{NEAR_ONE.low} and ×{NEAR_ONE.high} is grey: too close to 1 to call unusual.
            </div>
            <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
              <thead><tr style={{ color: "var(--text3)", textAlign: "left", background: "var(--surface2)" }}>
                <th style={{ padding: "6px 16px" }}>{FIELD_LABELS[field]}</th>
                <th>Before</th><th>This month</th><th>Change</th><th>Unusual this month</th>
              </tr></thead>
              <tbody>
                {drivers?.rows.map((d) => (
                  <tr key={d.key ?? "__others"} onClick={d.key === null ? undefined : () => openDriver(d.key as string)}
                      style={{ cursor: d.key === null ? "default" : "pointer", borderTop: "1px solid var(--border2)" }}>
                    <td style={{ padding: "6px 16px", color: d.key === null ? "var(--text3)" : undefined }}>
                      {driverLabel(field, d.key, d.others)}
                    </td>
                    <td style={MONO}>{fmtAmount(d.previous_month)}</td>
                    <td style={MONO}>{fmtAmount(d.this_month)}</td>
                    <td style={{ ...MONO, color: d.change >= 0 ? "var(--red)" : "var(--green)" }}>
                      {signed(d.change)}
                    </td>
                    <td style={{ color: "var(--text2)" }}>
                      {d.key === null
                        ? null
                        : drivers.lift_unavailable
                        ? <span style={{ color: "var(--text3)" }}>{drivers.lift_unavailable}</span>
                        : drivers.too_few_invoices
                        ? <span style={{ color: "var(--text3)" }}>too few invoices to say</span>
                        : d.unusual
                          ? <span title={`${d.unusual.in_month} of ${d.unusual.invoices_in_month} invoices this month`}
                                  data-near-one={String(isNearOne(d.unusual.lift))}
                                  style={isNearOne(d.unusual.lift) ? { color: "var(--text3)" } : { fontWeight: 600 }}>
                              {liftLabel(d.unusual.lift)}
                            </span>
                          : <span style={{ color: "var(--text3)" }}>not unusual</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table></div>
            {drivers?.too_few_invoices && (
              <div style={{ padding: "8px 16px", ...KIND_STYLE }}>
                Fewer than {drivers.min_invoices} invoices this month: a lift from so few would be noise, so only the euros are shown.
              </div>
            )}
          </div>

          {/* 4-5. The lines behind it, and what is at stake */}
          {linesError && !linesLoading && (
            <div className="card">
              <div className="card-header"><span className="card-title">Lines behind {linesError.key}</span></div>
              <div style={{ padding: 16, color: "var(--red)" }}>The lines could not be loaded: {linesError.text}</div>
            </div>
          )}
          {(lines || linesLoading) && (
            <div className="card">
              <div className="card-header">
                <span className="card-title">
                  {lines ? `Lines behind ${driverLabel(lines.field, lines.key)}` : "Checking lines…"}
                </span>
                {lines && (
                  <span className="card-hint">
                    Checked the {lines.checked} largest of {lines.total_lines} with Aito <code>_predict</code>
                  </span>
                )}
              </div>
              {lines && (
                <>
                  <div style={{ padding: "10px 16px", fontSize: 13 }}>
                    <strong>{fmtAmount(lines.at_stake.euros)}</strong> at stake if nobody looks
                    <span style={KIND_STYLE}> — flagged lines and likely duplicates, each line once. Not a saving.</span>
                  </div>
                  <div style={{ padding: "0 16px 10px" }}>
                    <div style={{ fontSize: 11, fontWeight: 600, color: "var(--text3)", textTransform: "uppercase", letterSpacing: ".5px", marginBottom: 6 }}>
                      What an assistant would do
                    </div>
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      {(Object.keys(MODE_LABELS) as Mode[]).map((m) => (
                        <span key={m} className={MODE_BADGE[m]} style={{ fontSize: 11.5 }}>
                          {MODE_LABELS[m]}: {lines.assistant_summary[m].lines} ({fmtAmount(lines.assistant_summary[m].euros)})
                        </span>
                      ))}
                    </div>
                    <div style={{ ...KIND_STYLE, marginTop: 6 }}>
                      By the bars the demo already uses: Form Fill fills an account on its own at{" "}
                      {Math.round(lines.assistant_bars.gl_autofill * 100)}%, Invoice Processing sends predictions under{" "}
                      {Math.round(lines.assistant_bars.review * 100)}% to review. Duplicates and flags that are not
                      about the account always go to a person. Hover a line for its reason.
                    </div>
                  </div>
                  <div style={{ overflowX: "auto" }}><table className="stack-table" style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
                    <thead><tr style={{ color: "var(--text3)", textAlign: "left", background: "var(--surface2)" }}>
                      <th style={{ padding: "6px 16px" }}>Invoice</th><th style={CELL}>Date</th>
                      {showVendor && <th style={CELL}>Vendor</th>}
                      <th style={CELL}>Amount</th><th style={CELL}>Check</th><th style={CELL}>Assistant</th>
                    </tr></thead>
                    <tbody>
                      {lines.lines.map(({ line, flag, overridden, assistant }) => (
                        <tr key={line.invoice_id} style={{ borderTop: "1px solid var(--border2)" }}>
                          <td style={{ ...MONO, padding: "6px 16px" }}><span className="stack-label">Invoice</span>{line.invoice_id}</td>
                          <td style={{ ...CELL, whiteSpace: "nowrap" }}><span className="stack-label">Date</span>{line.invoice_date}</td>
                          {showVendor && <td style={{ ...CELL, whiteSpace: "nowrap" }}><span className="stack-label">Vendor</span>{line.vendor}</td>}
                          <td style={{ ...MONO, ...CELL }}><span className="stack-label">Amount</span>{fmtAmount(line.amount)}</td>
                          <td style={CELL}>
                            <span className="stack-label">Check</span>
                            {flag ? (
                              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                                {/* Wraps: the full title pushed the assistant column off the card. */}
                                <span className="badge badge-amber" style={{ whiteSpace: "normal", lineHeight: 1.35 }}>{flag.title}</span>
                                {overridden
                                  ? <span style={KIND_STYLE}>corrected by a person; no explanation shown</span>
                                  : flag.why_value && (
                                    <WhyTooltip label={`GL ${flag.why_value}`} factors={flag.why} confidence={flag.why_p ?? 0} />
                                  )}
                              </span>
                            ) : <span style={{ color: "var(--text3)" }}>fits the pattern</span>}
                          </td>
                          <td style={{ ...CELL, paddingRight: 16 }}>
                            {assistant && <span className="stack-label">Assistant</span>}
                            {assistant && (
                              <span className={MODE_BADGE[assistant.mode]} title={assistant.because} style={{ whiteSpace: "nowrap" }}>
                                {MODE_LABELS[assistant.mode]}
                              </span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table></div>
                </>
              )}
            </div>
          )}
          {report && report.duplicates_at_stake > 0 && (
            <div style={KIND_STYLE}>
              Likely duplicates this month (same vendor and amount): {fmtAmount(report.duplicates_at_stake)} beyond the first copies.
            </div>
          )}
        </div>
      </div>
      <AitoPanel config={panelFor(report?.month ?? null, field)} />
    </>
  );
}
