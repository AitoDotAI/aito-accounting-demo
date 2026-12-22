"""Sales, payroll, budget and opening cash for a tenant, from published ratios (ADR 0034).

The purchase invoices already in the fixture are the anchor. Everything this
module adds is derived from them and a published Finnish figure in
data/sources/, so the new books agree with the spend the CFO view already
shows, and a reader can check each ratio against its source:

- a tenant's yearly revenue is its booked purchases divided by its
  industry's share of purchases in turnover (Statistics Finland, StatFin
  13vx), so its yearly EBITDA margin is its industry's published margin by
  construction: calibration, not a finding;
- revenue moves month to month with the industry's published turnover
  seasonality (StatFin klv/plv/rlv/tlv) and with customers won and lost;
- customers pay about as Finnish companies do (Asiakastieto 2020).

Every random stream is seeded from a stable digest of the tenant and the
stream's name, so the same input gives the same books on every machine.
"""

import csv
import hashlib
import random
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

SOURCES = Path(__file__).resolve().parent / "sources"
STATEMENTS_CSV = SOURCES / "statfin_13vx_financial_statements.csv"
SEASONALITY_CSV = SOURCES / "statfin_turnover_index.csv"
STATEMENTS_SOURCE = "StatFin 13vx (Tilastokeskus, yritysten rakenne- ja tilinpäätöstilasto)"

CAPEX_ACCOUNT = "1600"
# The fixture's purchase accounts on the 13vx cost lines (ADR 0034, table 2).
COST_LINE = {
    "4100": "materials", "4400": "materials",
    "4600": "external_services", "5400": "external_services",
    "4500": "other_costs", "5100": "other_costs", "5200": "other_costs",
    "5300": "other_costs", "6100": "other_costs", "6200": "other_costs",
}

# The word in a tenant's name, to its 13vx industry row (ADR 0034, table 1).
INDUSTRY_WORDS = {
    "Construction": "F", "Building": "F",
    "Logistics": "H", "Marine": "H", "Transport": "H",
    "Retail": "G47",
    "Software": "J62", "Digital": "J62", "Networks": "J62",
    "Consulting": "M70", "Engineering": "M71",
    "Manufacturing": "C", "Steel": "C", "Machinery": "C", "Chemicals": "C", "Packaging": "C",
    "Pharma": "C", "Automotive": "C", "Robotics": "C", "Industries": "C", "Forest": "C",
    "Mining": "C",
    "Energy": "D",
}
ALL_INDUSTRIES = "BTSXK"
# The turnover index series each 13vx row takes its seasonality from. The
# all-industries row has no single index: it averages the four sector totals.
SEASONALITY_SERIES = {
    "F": ["F"], "H": ["H"], "G47": ["G47"], "J62": ["J62"], "M70": ["M702"], "M71": ["M71"],
    "C": ["C"], "D": ["D"], ALL_INDUSTRIES: ["G", "C", "F", "H_I_J_L_M_N_R_S"],
}

# Asiakastieto, "Kassanhallinta: toimialoilla on isot erot myyntisaatavien
# kierrossa", 11.11.2020: Finnish companies collect receivables in 27 days
# (about 8,000 financial statements); law firms in 61 and ship builders over
# 60; retail in about 3, because it is card and cash sales. Professional
# services (M) take the middle of the article's 50-70 day band.
DAYS_TO_COLLECT = {"default": 27, "M": 55}
# The article's typical SME payment term is 7-14 days; 30-60 days is common
# in international trade, which large tenants are taken to do.
PAYMENT_TERM_DAYS = {"sme": 14, "large": 30}
# A few invoices stay unpaid well past due: the reason collections exist.
NEVER_PAID_SHARE = 0.03

# Customers billed in a month, by size tier, and the share won and lost
# each year (ADR 0034 review note: a few per tenant per year).
CUSTOMER_COUNT = {"small": 12, "midmarket": 30, "large": 80, "enterprise": 200}
CHURN_PER_YEAR = 0.15
# Holiday pay (lomaraha): about half a month's pay, paid in June under the
# common collective agreements.
HOLIDAY_PAY_MONTHS = 0.5
BUDGET_CHANGE = 0.10


@dataclass(frozen=True)
class Industry:
    tol: str
    size_class: str
    year: str


def rng_for(customer_id: str, stream: str) -> random.Random:
    digest = hashlib.sha256(f"{customer_id}:{stream}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


TEXT_COLUMNS = {"year", "tol", "industry", "size_class"}


def _number(value: str) -> float | None:
    # A blank cell is a figure the table does not publish (confidentiality).
    return float(value) if value != "" else None


def load_statement_rows(path: Path = STATEMENTS_CSV) -> dict[tuple, dict]:
    rows = {}
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            rows[(row["tol"], row["size_class"], row["year"])] = {
                k: _number(v) if k not in TEXT_COLUMNS else v for k, v in row.items()}
    return rows


def load_seasonality(path: Path = SEASONALITY_CSV) -> dict[str, list[float]]:
    """Each series' month-of-year profile: the index over its year's mean, averaged over full years."""
    by_series: dict[str, dict[str, dict[int, float]]] = defaultdict(lambda: defaultdict(dict))
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            if row["index_2021_100"]:
                by_series[row["industry"]][row["month"][:4]][int(row["month"][5:])] = float(row["index_2021_100"])
    profiles = {}
    for series, years in by_series.items():
        full = [months for months in years.values() if len(months) == 12]
        profiles[series] = [statistics.mean(m[i] / statistics.mean(m.values()) for m in full)
                            for i in range(1, 13)]
    return profiles


def industry_for(name: str, size_tier: str) -> Industry:
    words = name.replace(",", " ").split()
    tol = next((INDUSTRY_WORDS[w] for w in words if w in INDUSTRY_WORDS), ALL_INDUSTRIES)
    size_class = "large" if size_tier in ("enterprise", "large") else "sme"
    # 13vx publishes no 2024 row for manufacturing.
    return Industry(tol, size_class, "2023" if tol == "C" else "2024")


def month_add(month: str, n: int) -> str:
    index = int(month[:4]) * 12 + int(month[5:7]) - 1 + n
    return f"{index // 12}-{index % 12 + 1:02d}"


def season(seasonality: dict, tol: str, month: str) -> float:
    series = SEASONALITY_SERIES[tol]
    return statistics.mean(seasonality[s][int(month[5:7]) - 1] for s in series)


def generate_books(customer: dict, purchases: list[dict], statements: dict, seasonality: dict) -> dict:
    cid = customer["customer_id"]
    industry = industry_for(customer["name"], customer["size_tier"])
    row = statements[(industry.tol, industry.size_class, industry.year)]
    purchase_pct = row["materials_pct"] + row["external_services_pct"] + row["other_costs_pct"]
    # The published lines do not sum to 100 (other operating income, stock
    # changes); payroll takes the remainder so EBITDA is the published one.
    personnel_pct = 100 - purchase_pct - row["ebitda_pct"]

    booked = [p for p in purchases if p.get("routed", True) and p["gl_code"] != CAPEX_ACCOUNT]
    bought = defaultdict(float)
    for p in booked:
        bought[p["invoice_date"][:7]] += float(p["amount"])
    first, last = min(bought), max(bought)
    months = [first]
    while months[-1] < last:
        months.append(month_add(months[-1], 1))
    years = [months[i:i + 12] for i in range(0, len(months), 12)]

    revenue, customers = _monthly_revenue(cid, customer["size_tier"], industry, seasonality, years,
                                          bought, purchase_pct)
    sales = _sales_invoices(cid, industry, revenue, customers)
    end = date.fromisoformat(f"{month_add(last, 1)}-01") - timedelta(days=1)
    receipts = _receipts(cid, industry, sales, end)
    payroll = _payroll(cid, years, revenue, personnel_pct)
    budgets = _budgets(cid, years, revenue, booked, payroll)

    first_costs = bought[first] + sum(p["amount"] for p in payroll if p["date"][:7] == first)
    year_one_revenue = sum(revenue[m] for m in years[0])
    target = DAYS_TO_COLLECT["M" if industry.tol.startswith("M") else "default"]
    inventory, opening_stock, stock_raised = _inventory(cid, booked, years, revenue, row)
    receivables = year_one_revenue / 365 * target
    financial_assets = row["financial_assets_pct_of_turnover"] / 100 * year_one_revenue
    opening = {
        "customer_id": cid, "date": f"{first}-01",
        # Financial assets less the receivables a tenant this size carries;
        # never under one month of costs.
        "cash": round(max(financial_assets - receivables, first_costs), 2),
        "basis": "financial assets % of turnover (StatFin 13vx) less typical receivables",
        "stock": opening_stock,
        # Raised above the industry's days of stock where purchase timing
        # would otherwise take stock below zero; recorded, not hidden.
        "stock_raised_by": stock_raised,
    }
    profile = {
        "customer_id": cid, "tol": industry.tol, "industry": row["industry"],
        "size_class": industry.size_class, "year": industry.year, "source": STATEMENTS_SOURCE,
        "purchase_pct": round(purchase_pct, 1), "personnel_pct": round(personnel_pct, 1),
        "personnel_pct_published": row["personnel_pct"], "ebitda_pct": row["ebitda_pct"],
        "inventory_days": row["inventory_days_of_materials"] or 0.0,
    }
    return {"profile": profile, "sales_invoices": sales, "receipts": receipts,
            "payroll": payroll, "budgets": budgets, "inventory": inventory,
            "opening_balance": opening}


def _inventory(cid, booked, years, revenue, row):
    """Materials go into stock and are expensed as goods are sold (ADR 0035).

    A month's materials expense is the year's materials purchases in
    proportion to the month's revenue, so a year expenses what it bought and
    a month expenses what it sold, however lumpy the buying. Opening stock is
    the industry's days of stock (13vx inventories over materials use),
    raised where purchase timing would take stock below zero.
    """
    bought = defaultdict(int)
    for p in booked:
        if COST_LINE.get(p["gl_code"]) == "materials":
            bought[p["invoice_date"][:7]] += round(float(p["amount"]) * 100)
    expensed = {}
    for year in years:
        year_cents = sum(bought[m] for m in year)
        year_revenue = sum(revenue[m] for m in year)
        shares = [round(year_cents * revenue[m] / year_revenue) for m in year]
        shares[-1] += year_cents - sum(shares)          # the year expenses exactly what it bought
        expensed.update(zip(year, shares))
    days = row["inventory_days_of_materials"] or 0.0
    opening = round(days / 365 * sum(bought[m] for m in years[0]))
    lowest, stock = 0, 0
    for year in years:
        for m in year:
            stock += bought[m] - expensed[m]
            lowest = min(lowest, stock)
    raised = -lowest if opening + lowest < 0 else 0
    stock = opening + raised
    rows = []
    for year in years:
        for m in year:
            stock += bought[m] - expensed[m]
            rows.append({"customer_id": cid, "month": m, "materials_purchased": bought[m] / 100,
                         "materials_expensed": expensed[m] / 100, "closing_stock": stock / 100})
    return rows, (opening + raised) / 100, raised / 100


def _monthly_revenue(cid, tier, industry, seasonality, years, bought, purchase_pct):
    """Revenue per month: seasonality times the customers active, scaled per year
    so each year's revenue is that year's purchases over the purchase share.

    Returns the revenue by month and the customers, as [weight, first month,
    last month], that the month's invoices are billed to.
    """
    rng = rng_for(cid, "customers")
    count = CUSTOMER_COUNT.get(tier, 30)
    churn = max(1, round(CHURN_PER_YEAR * count))
    first, last = years[0][0], years[-1][-1]
    # (weight, first month, last month) per customer.
    customers = [[rng.paretovariate(1.5), first, last] for _ in range(count)]
    for year in years:
        for c in rng.sample(customers, churn):
            c[2] = min(c[2], rng.choice(year))                 # lost
        for _ in range(churn):
            customers.append([rng.paretovariate(1.5), rng.choice(year), last])   # won
    raw = {m: season(seasonality, industry.tol, m) * sum(w for w, a, b in customers if a <= m <= b)
           for year in years for m in year}
    revenue = {}
    for year in years:
        target = 100 * sum(bought[m] for m in year) / purchase_pct
        total = sum(raw[m] for m in year)
        for m in year:
            revenue[m] = target * raw[m] / total
    return revenue, customers


def _sales_invoices(cid, industry, revenue, customers) -> list[dict]:
    rng = rng_for(cid, "sales")
    sales = []
    for month, total in revenue.items():
        if industry.tol == "G47":
            # Retail sells to consumers: one card-sales settlement a day.
            days = range(1, 29)
            lines = [(f"Card sales {month}-{d:02d}", "CARD", d) for d in days]
            weights = [rng.lognormvariate(0, 0.1) for _ in lines]
        else:
            active = [(i, c) for i, c in enumerate(customers) if c[1] <= month <= c[2]]
            lines = [(f"Customer {i:03d}", f"{cid}-B{i:03d}", rng.randint(1, 28)) for i, _ in active]
            weights = [c[0] * rng.lognormvariate(0, 0.15) for _, c in active]
        cents_total = round(total * 100)
        cents = [round(cents_total * w / sum(weights)) for w in weights]
        cents[cents.index(max(cents))] += cents_total - sum(cents)    # the month sums exactly
        for (buyer, business_id, day), c in zip(lines, cents):
            sales.append({"sale_id": f"{cid}-S{len(sales):06d}", "customer_id": cid,
                          "buyer": buyer, "buyer_business_id": business_id,
                          "invoice_date": f"{month}-{day:02d}", "amount": c / 100})
    return sales


def _receipts(cid, industry, sales, end: date) -> list[dict]:
    rng = rng_for(cid, "receipts")
    size_class = industry.size_class
    term = PAYMENT_TERM_DAYS[size_class]
    target = DAYS_TO_COLLECT["M" if industry.tol.startswith("M") else "default"]
    receipts = []
    for s in sales:
        issued = date.fromisoformat(s["invoice_date"])
        if s["buyer_business_id"] == "CARD":
            paid = issued + timedelta(days=rng.choice((1, 2)))     # card settlement
        else:
            if rng.random() < NEVER_PAID_SHARE:
                continue
            delay = rng.lognormvariate(0, 0.6) * max(1, target - term)
            paid = issued + timedelta(days=term + round(delay))
        if paid <= end:
            receipts.append({"receipt_id": f"{s['sale_id']}-R", "customer_id": cid,
                             "sale_id": s["sale_id"], "date": paid.isoformat(), "amount": s["amount"]})
    return receipts


def _payroll(cid, years, revenue, personnel_pct) -> list[dict]:
    payroll = []
    for year in years:
        annual = personnel_pct / 100 * sum(revenue[m] for m in year)
        # A year may be short (the fixture's last months); pay is spread over
        # the months it has, plus holiday pay if June is one of them.
        june = any(m[5:] == "06" for m in year)
        base = annual / (len(year) + (HOLIDAY_PAY_MONTHS if june else 0))
        for m in year:
            payroll.append({"entry_id": f"{cid}-P{m}", "customer_id": cid, "date": f"{m}-15",
                            "kind": "salaries", "amount": round(base, 2)})
            if m[5:] == "06":
                payroll.append({"entry_id": f"{cid}-P{m}-H", "customer_id": cid, "date": f"{m}-15",
                                "kind": "holiday pay", "amount": round(base * HOLIDAY_PAY_MONTHS, 2)})
    return payroll


def _budgets(cid, years, revenue, booked, payroll) -> list[dict]:
    """Year two only: last year's actual for the same month, times a planned change."""
    if len(years) < 2:
        return []
    rng = rng_for(cid, "budget")
    actual: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for m, amount in revenue.items():
        actual["revenue"][m] += amount
    for p in booked:
        actual[COST_LINE.get(p["gl_code"], "other_costs")][p["invoice_date"][:7]] += float(p["amount"])
    for p in payroll:
        actual["personnel"][p["date"][:7]] += p["amount"]
    budgets = []
    for group in ("revenue", "materials", "external_services", "other_costs", "personnel"):
        change = rng.uniform(-BUDGET_CHANGE, BUDGET_CHANGE)
        for m in years[1]:
            budgets.append({"customer_id": cid, "month": m, "account_group": group,
                            "amount": round(actual[group][month_add(m, -12)] * (1 + change), 2)})
    return budgets
