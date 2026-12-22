"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { useCustomer } from "@/lib/customer-context";
import { useCustomerEffect } from "@/lib/use-customer-effect";
import { useDeveloperMode } from "@/lib/developer-mode";
import { apiFetch } from "@/lib/api";

interface NavItem {
  href: string;
  label: string;
  badgeKey?: "invoices" | "matching" | "anomalies";
  badgeRed?: boolean;
}

interface Badges {
  // null = the backend has no count to give: no precompute (or one
  // refused as stale) and nothing cached yet. Distinct from 0.
  invoices: number | null;
  matching: number | null;
  anomalies: number | null;
}

// `developerOnly` sections are the engineering evidence (evaluations,
// quality metrics): worth a developer's time, noise to an accountant.
const NAV_ITEMS: { section: string; developerOnly?: boolean; items: NavItem[] }[] = [
  { section: "Featured", items: [
    { href: "/", label: "Same vendor, different tenants" },
  ]},
  { section: "Payables", items: [
    { href: "/invoices", label: "Invoice Processing", badgeKey: "invoices" },
    { href: "/matching", label: "Payment Matching", badgeKey: "matching" },
    { href: "/formfill", label: "Smart Form Fill" },
  ]},
  { section: "Accounting", items: [
    { href: "/anomalies", label: "Anomaly Detection", badgeKey: "anomalies", badgeRed: true },
  ]},
  { section: "CFO office", items: [
    { href: "/cfo", label: "Spend: why it moved" },
    { href: "/cfo/group", label: "Group: intercompany" },
  ]},
  { section: "Governance", items: [
    { href: "/rulemining", label: "1 · Discover patterns" },
    { href: "/quality/overrides", label: "2 · Review overrides" },
    { href: "/quality/rules", label: "3 · Measure rules" },
  ]},
  { section: "Quality", developerOnly: true, items: [
    { href: "/quality/overview", label: "System Overview" },
    { href: "/quality/predictions", label: "Prediction Quality" },
    { href: "/quality/evaluations", label: "Evaluations Matrix" },
  ]},
  { section: "Setup", items: [
    { href: "/integrations", label: "Integrations" },
  ]},
  { section: "For procurement", items: [
    { href: "/procurement", label: "Security, DPA, SLA, pricing" },
  ]},
];

export default function Nav() {
  const pathname = usePathname();
  const { customerId } = useCustomer();
  const { developerMode, setDeveloperMode } = useDeveloperMode();
  const [badges, setBadges] = useState<Badges | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  useCustomerEffect(() => {
    let active = true;
    setBadges(null);
    apiFetch<Badges>(`/api/nav/badges?customer_id=${encodeURIComponent(customerId)}`)
      .then((d) => { if (active) setBadges(d); })
      .catch(() => {});
    return () => { active = false; };
  }, [customerId]);

  // Auto-close the mobile drawer when the user navigates to a new page.
  useEffect(() => { setDrawerOpen(false); }, [pathname]);

  return (
    <>
      <div className="nav-mobile-bar">
        <button
          className="nav-mobile-hamburger"
          onClick={() => setDrawerOpen((v) => !v)}
          aria-label={drawerOpen ? "Close menu" : "Open menu"}
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            <path d="M3 6h18M3 12h18M3 18h18" />
          </svg>
        </button>
        <span className="nav-mobile-title">Predictive Ledger</span>
      </div>
      {drawerOpen && (
        <div className="nav-overlay" onClick={() => setDrawerOpen(false)} />
      )}
      <nav className={`nav ${drawerOpen ? "open" : ""}`}>
        <div className="nav-logo">
          <div className="nav-logo-mark">
            <div className="nav-logo-icon">
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
                <path d="M3 4h10M3 7h10M3 10h6" stroke="#0d1520" strokeWidth="1.8" strokeLinecap="round"/>
              </svg>
            </div>
            <span className="nav-logo-text">Predictive Ledger</span>
          </div>
          <div className="nav-logo-sub">Powered by Aito.ai</div>
        </div>

        {NAV_ITEMS.filter((section) => developerMode || !section.developerOnly).map((section) => (
          <div key={section.section}>
            <div className="nav-section">{section.section}</div>
            {section.items.map((item) => {
              const count = item.badgeKey && badges ? badges[item.badgeKey] : undefined;
              // null means the backend does not know: the precompute was
              // absent or refused and nothing has computed a replacement.
              // The page will show real numbers, so print nothing rather
              // than a count that contradicts it.
              const showBadge = typeof count === "number" && count > 0;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`nav-item ${pathname === item.href ? "active" : ""}`}
                >
                  {item.label}
                  {showBadge && (
                    <span className={`nav-badge ${item.badgeRed ? "red" : ""}`}>
                      {count}
                    </span>
                  )}
                </Link>
              );
            })}
          </div>
        ))}

        <label className="nav-developer-toggle">
          <input
            type="checkbox"
            checked={developerMode}
            onChange={(e) => setDeveloperMode(e.target.checked)}
          />
          Developer view
        </label>
      </nav>
    </>
  );
}
