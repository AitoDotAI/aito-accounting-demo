"use client";

import { useEffect, useState } from "react";
import Nav from "@/components/shell/Nav";
import TopBar from "@/components/shell/TopBar";
import { apiFetch, fmtAmount } from "@/lib/api";

// A group's intercompany lines for a month (ADR 0036). Lines without a shared
// reference are paired by the measured hybrid: the rule proposes the seller's
// line, Aito says how sure it is, and at the gate the pair is matched
// automatically; the rest go to a person with the reason.

interface Group { group_id: string; parent: string | null; members: string[] }
interface Match {
  purchase_id: string; buyer: string; amount: number; booked: string; description: string;
  proposed: string | null; p: number | null; decision: "auto" | "person"; reason: string;
}
interface Difference {
  ic_reference: string | null; purchase_id?: string; seller: string | null; buyer: string;
  seller_amount: number | null; buyer_amount: number | null; reason: string; detail: string;
}
interface IcView {
  group_id: string; month: string; names: Record<string, string>; matches: Match[];
  summary: Record<"auto" | "person", { lines: number; euros: number }>;
  eliminated: number; differences: Difference[]; auto_match_p: number; caveat: string; error?: string;
}

const NOTE = { fontSize: 10.5, color: "var(--text3)", fontStyle: "italic" as const };

export default function GroupIntercompanyPage() {
  const [groups, setGroups] = useState<Group[]>([]);
  const [groupId, setGroupId] = useState<string>("");
  const [month, setMonth] = useState("2026-03");
  const [view, setView] = useState<IcView | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<{ groups: Group[]; error?: string }>("/api/cfo/groups")
      .then((d) => {
        if (d.error) setError(d.error);
        setGroups(d.groups ?? []);
        if (d.groups?.length) setGroupId(d.groups[0].group_id);
      })
      .catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    if (!groupId) return;
    let current = true;
    setView(null);
    apiFetch<IcView>(`/api/cfo/group/ic?group_id=${encodeURIComponent(groupId)}&month=${month}`)
      .then((d) => { if (current) { if (d.error) setError(d.error); else { setError(null); setView(d); } } })
      .catch((e) => { if (current) setError(String(e)); });
    return () => { current = false; };
  }, [groupId, month]);

  const name = (id: string | null) => (id && view?.names[id]) || id || "—";

  return (
    <>
      <Nav />
      <div className="main">
        <TopBar
          breadcrumb="CFO office"
          title="Group: intercompany"
          subtitle={view ? `${view.group_id} · ${view.month} · ${view.matches.length} lines without a shared reference` : error ? "Not available" : "Loading…"}
          live={!!view}
          actions={
            <span style={{ display: "flex", gap: 8 }}>
              <select className="btn btn-outline" aria-label="Group" value={groupId} onChange={(e) => setGroupId(e.target.value)}>
                {groups.map((g) => <option key={g.group_id} value={g.group_id}>{g.group_id}</option>)}
              </select>
              <input className="btn btn-outline" type="month" aria-label="Month" value={month}
                     onChange={(e) => e.target.value && setMonth(e.target.value)} />
            </span>
          }
        />
        <div className="content">
          {error && <div className="card" style={{ padding: 16, color: "var(--red)" }}>{error}</div>}
          {view && (
            <>
              <div className="metrics">
                <div className="metric highlight">
                  <div className="metric-label">Matched automatically</div>
                  <div className="metric-value" style={{ fontSize: 22 }}>{view.summary.auto.lines} · {fmtAmount(view.summary.auto.euros)}</div>
                </div>
                <div className="metric">
                  <div className="metric-label">For a person</div>
                  <div className="metric-value" style={{ fontSize: 22 }}>{view.summary.person.lines} · {fmtAmount(view.summary.person.euros)}</div>
                </div>
                <div className="metric">
                  <div className="metric-label">Eliminated this month</div>
                  <div className="metric-value" style={{ fontSize: 22 }}>{fmtAmount(view.eliminated)}</div>
                </div>
                <div className="metric">
                  <div className="metric-label">Elimination differences</div>
                  <div className="metric-value" style={{ fontSize: 22 }}>{view.differences.length}</div>
                </div>
              </div>
              <div style={NOTE}>
                The rule proposes the seller&apos;s line. Aito says how sure it is. At{" "}
                {Math.round(view.auto_match_p * 100)}% or above the pair is matched automatically; the rest go to a person
                with the reason. {view.caveat}
              </div>

              <div className="card">
                <div className="card-header"><span className="card-title">Lines without a shared reference</span></div>
                <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
                  <thead><tr style={{ color: "var(--text3)", textAlign: "left", background: "var(--surface2)" }}>
                    <th style={{ padding: "6px 16px" }}>Buyer</th><th>Booked</th><th>Buyer&apos;s text</th><th>Amount</th>
                    <th>Likeliest seller line</th><th>Aito</th><th>Decision</th><th>How it differs</th>
                  </tr></thead>
                  <tbody>
                    {view.matches.map((m) => (
                      <tr key={m.purchase_id} style={{ borderTop: "1px solid var(--border2)" }}>
                        <td style={{ padding: "6px 16px" }}>{name(m.buyer)}</td>
                        <td>{m.booked}</td>
                        <td style={{ fontFamily: "'IBM Plex Mono', monospace" }}>{m.description}</td>
                        <td style={{ fontFamily: "'IBM Plex Mono', monospace" }}>{fmtAmount(m.amount)}</td>
                        <td style={{ fontFamily: "'IBM Plex Mono', monospace" }}>{m.proposed ?? "—"}</td>
                        <td>{m.p === null ? "—" : `${Math.round(m.p * 100)}%`}</td>
                        <td>
                          <span className={m.decision === "auto" ? "badge badge-green" : "badge badge-gold"}>
                            {m.decision === "auto" ? "Matched automatically" : "A person"}
                          </span>
                        </td>
                        <td>{m.reason}</td>
                      </tr>
                    ))}
                    {view.matches.length === 0 && (
                      <tr><td colSpan={8} style={{ padding: 16, color: "var(--text3)" }}>Every line this month carries a shared reference.</td></tr>
                    )}
                  </tbody>
                </table></div>
              </div>

              <div className="card">
                <div className="card-header">
                  <span className="card-title">Elimination differences</span>
                  <span className="card-hint">Not forced to zero: each with its likely reason</span>
                </div>
                <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
                  <thead><tr style={{ color: "var(--text3)", textAlign: "left", background: "var(--surface2)" }}>
                    <th style={{ padding: "6px 16px" }}>Reason</th><th>Seller</th><th>Buyer</th><th>Seller amount</th><th>Buyer amount</th><th>Detail</th>
                  </tr></thead>
                  <tbody>
                    {view.differences.map((d, i) => (
                      <tr key={`${d.ic_reference ?? d.purchase_id}-${i}`} style={{ borderTop: "1px solid var(--border2)" }}>
                        <td style={{ padding: "6px 16px" }}>{d.reason}</td>
                        <td>{name(d.seller)}</td>
                        <td>{name(d.buyer)}</td>
                        <td style={{ fontFamily: "'IBM Plex Mono', monospace" }}>{d.seller_amount === null ? "—" : fmtAmount(d.seller_amount)}</td>
                        <td style={{ fontFamily: "'IBM Plex Mono', monospace" }}>{d.buyer_amount === null ? "—" : fmtAmount(d.buyer_amount)}</td>
                        <td>{d.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table></div>
              </div>
            </>
          )}
        </div>
      </div>
    </>
  );
}
