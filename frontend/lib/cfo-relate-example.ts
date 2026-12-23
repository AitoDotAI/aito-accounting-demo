// The `_relate` query behind the CFO view's "Unusual this month" column, as
// the side panel shows it. It mirrors src/unusual_this_month.py and
// src/aito_v2_client.relate_features; keep the three in step.

const CAPEX_ACCOUNT = "1600";

function nextMonth(month: string): string {
  const [year, m] = month.split("-").map(Number);
  return m === 12 ? `${year + 1}-01` : `${year}-${String(m + 1).padStart(2, "0")}`;
}

/** The query for `month` and the tab on screen. "CUST-0000" is swapped for
 * the selected tenant by the panel. Account groups are derived in the app,
 * not stored in Aito, so that tab shows the account query. */
export function relateExample(month: string, field: string) {
  return {
    from: "invoices",
    where: {
      $on: [
        { invoice_date: { $gte: `${month}-01`, $lt: `${nextMonth(month)}-01` } },
        // An explicit $and: a v2 relate given a multi-key dict keeps one key.
        { $and: [{ customer_id: "CUST-0000" }, { routed: true }, { gl_code: { $not: CAPEX_ACCOUNT } }] },
      ],
    },
    relate: [field === "account_group" ? "gl_code" : field],
    select: ["related", "lift", "fs"],
    orderBy: "lift",
    limit: 1000,
  };
}
