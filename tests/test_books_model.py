"""Sales, payroll, budget and cash generated from published ratios (ADR 0034).

Every check here is one a reader could make against the sources in
data/sources/: the margin a tenant ends up with is its industry's published
margin, its seasonality is its industry's published turnover pattern, and its
customers pay about as Finnish companies do.
"""

import statistics
from collections import defaultdict

import pytest

from data.books_model import (
    DAYS_TO_COLLECT,
    generate_books,
    industry_for,
    load_seasonality,
    load_statement_rows,
)

STATEMENTS = load_statement_rows()
SEASONALITY = load_seasonality()


def purchases(customer_id, monthly=50_000.0, months=24, start=(2024, 5)):
    """A tenant buying the same every month, across all three cost lines."""
    out, (year, month) = [], start
    for i in range(months):
        ym = f"{year}-{month:02d}"
        for gl, share in (("4400", 0.6), ("5400", 0.2), ("5100", 0.2)):
            out.append({"invoice_id": f"{customer_id}-{i}-{gl}", "customer_id": customer_id,
                        "invoice_date": f"{ym}-15", "amount": round(monthly * share, 2),
                        "gl_code": gl, "routed": True})
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return out


def tenant(name, tier="midmarket", cid="CUST-9300"):
    return {"customer_id": cid, "name": name, "size_tier": tier}


def books_for(name, tier="midmarket", cid="CUST-9300"):
    return generate_books(tenant(name, tier, cid), purchases(cid), STATEMENTS, SEASONALITY)


def monthly(rows, amount="amount", date="invoice_date"):
    out = defaultdict(float)
    for r in rows:
        out[r[date][:7]] += r[amount]
    return out


# ── Industry ────────────────────────────────────────────────────────

def test_the_industry_comes_from_the_word_in_the_name():
    assert industry_for("Tornio Construction Oy", "small").tol == "F"
    assert industry_for("Lahti Software Oy", "small").tol == "J62"


def test_a_generic_name_uses_the_all_industries_row():
    assert industry_for("Oulu Holding Oy", "small").tol == "BTSXK"


def test_enterprise_and_large_tiers_use_the_large_company_row():
    assert industry_for("Oulu Holding Oy", "enterprise").size_class == "large"
    assert industry_for("Oulu Holding Oy", "midmarket").size_class == "sme"


def test_manufacturing_uses_2023_because_13vx_has_no_2024_row():
    assert industry_for("Vaasa Steel Oy", "small").year == "2023"


# ── Margin ──────────────────────────────────────────────────────────

def ebitda_by_year(books, purchase_rows):
    revenue = monthly(books["sales_invoices"])
    payroll = monthly(books["payroll"], date="date")
    bought = monthly(purchase_rows)
    years = {}
    for start in ("2024-05", "2025-05"):
        months = [m for m in revenue if start <= m < f"{int(start[:4]) + 1}-05"]
        r = sum(revenue[m] for m in months)
        cost = sum(bought[m] + payroll[m] for m in months)
        years[start] = 100 * (r - cost) / r
    return years


@pytest.mark.parametrize("name,tier", [
    ("Tornio Construction Oy", "small"), ("Lahti Software Oy", "midmarket"),
    ("Kemi Retail Oy", "small"), ("Oulu Holding Oy", "enterprise"), ("Vaasa Steel Oy", "large"),
])
def test_each_years_ebitda_is_within_1_5_points_of_the_published_margin(name, tier):
    cid = "CUST-9301"
    books = generate_books(tenant(name, tier, cid), purchases(cid), STATEMENTS, SEASONALITY)
    published = books["profile"]["ebitda_pct"]

    for year, margin in ebitda_by_year(books, purchases(cid)).items():
        assert abs(margin - published) <= 1.5, (year, margin, published)


def test_the_monthly_margin_moves_so_a_margin_question_has_sales_side_answers():
    # Purchases are flat in this tenant, so any movement is the sales side.
    cid = "CUST-9302"
    books = generate_books(tenant("Lahti Software Oy", cid=cid), purchases(cid), STATEMENTS, SEASONALITY)
    revenue, payroll = monthly(books["sales_invoices"]), monthly(books["payroll"], date="date")
    margins = [100 * (revenue[m] - 50_000 - payroll[m]) / revenue[m] for m in sorted(revenue)]

    assert statistics.pstdev(margins) > 2.0


def test_customers_are_won_and_lost_during_the_years():
    books = books_for("Lahti Software Oy")
    by_buyer = defaultdict(set)
    for s in books["sales_invoices"]:
        by_buyer[s["buyer_business_id"]].add(s["invoice_date"][:7])
    first, last = "2024-05", "2026-04"

    assert any(min(ms) > first for ms in by_buyer.values()), "no customer won"
    assert any(max(ms) < last for ms in by_buyer.values()), "no customer lost"


# ── Seasonality ─────────────────────────────────────────────────────

def test_construction_sells_less_in_january_than_in_september():
    # StatFin rlv/14lz: January 0.73, September 1.12 of the yearly average.
    revenue = monthly(books_for("Tornio Construction Oy", cid="CUST-9303")["sales_invoices"])

    assert revenue["2025-01"] < revenue["2025-09"]


def test_the_seasonality_is_read_from_the_published_index():
    assert SEASONALITY["F"][0] == pytest.approx(0.729, abs=0.001)


# ── Receivables ─────────────────────────────────────────────────────

def median_days_to_collect(books):
    paid = {r["sale_id"]: r["date"] for r in books["receipts"]}
    from datetime import date
    days = [(date.fromisoformat(paid[s["sale_id"]]) - date.fromisoformat(s["invoice_date"])).days
            for s in books["sales_invoices"] if s["sale_id"] in paid]
    return statistics.median(days)


def test_a_typical_tenant_collects_in_about_27_days():
    assert 20 <= median_days_to_collect(books_for("Oulu Holding Oy", cid="CUST-9304")) <= 35


def test_retail_is_paid_within_days():
    assert median_days_to_collect(books_for("Kemi Retail Oy", cid="CUST-9305")) < 7


def test_professional_services_wait_longer():
    assert 40 <= median_days_to_collect(books_for("Turku Consulting Oy", cid="CUST-9306")) <= 65


def test_some_invoices_stay_unpaid_long_past_due():
    # Not just the last weeks' invoices: some more than 90 days old at the end.
    books = books_for("Oulu Holding Oy", cid="CUST-9307")
    paid = {r["sale_id"] for r in books["receipts"]}

    assert any(s["sale_id"] not in paid and s["invoice_date"] < "2026-01-30"
               for s in books["sales_invoices"])


def test_the_collection_targets_name_their_source():
    assert DAYS_TO_COLLECT["default"] == 27


# ── Payroll, budget, cash ───────────────────────────────────────────

def test_holiday_pay_makes_june_payroll_the_largest():
    payroll = monthly(books_for("Oulu Holding Oy", cid="CUST-9308")["payroll"], date="date")

    assert max(payroll, key=payroll.get)[5:] == "06"


def test_there_is_a_budget_for_the_second_year_only():
    budgets = books_for("Oulu Holding Oy", cid="CUST-9309")["budgets"]

    assert budgets and all(b["month"] >= "2025-05" for b in budgets)


def test_a_budget_is_last_years_actual_with_a_planned_change_of_at_most_10_percent():
    books = books_for("Oulu Holding Oy", cid="CUST-9310")
    revenue = monthly(books["sales_invoices"])
    for b in books["budgets"]:
        if b["account_group"] != "revenue":
            continue
        last_year = revenue[f"{int(b['month'][:4]) - 1}{b['month'][4:]}"]
        assert abs(b["amount"] / last_year - 1) <= 0.10 + 1e-9


def test_opening_cash_covers_at_least_a_month_of_costs():
    books = books_for("Oulu Holding Oy", cid="CUST-9311")
    first_month_costs = 50_000 + monthly(books["payroll"], date="date")["2024-05"]

    assert books["opening_balance"]["cash"] >= first_month_costs


# ── Reproducible, and says where it came from ───────────────────────

def test_the_same_input_gives_the_same_books():
    assert books_for("Oulu Holding Oy", cid="CUST-9312") == books_for("Oulu Holding Oy", cid="CUST-9312")


def test_the_profile_names_the_source_row_it_used():
    profile = books_for("Tornio Construction Oy", tier="small", cid="CUST-9313")["profile"]

    assert (profile["tol"], profile["size_class"], profile["year"]) == ("F", "sme", "2024")
    assert profile["source"].startswith("StatFin 13vx")


def test_a_short_last_year_still_lands_on_the_published_margin():
    # A small tenant may have no booked purchases in the last month: its
    # second year is 11 months, and payroll must be spread over 11, not 12.
    cid = "CUST-9314"
    bought = purchases(cid, months=23)
    books = generate_books(tenant("Lahti Software Oy", "small", cid), bought, STATEMENTS, SEASONALITY)

    for year, margin in ebitda_by_year(books, bought).items():
        assert abs(margin - books["profile"]["ebitda_pct"]) <= 1.5, (year, margin)


# ── Inventory: materials expensed on use (ADR 0035) ─────────────────

def lumpy_purchases(customer_id):
    """Materials bought in two big lots a year; services and other costs monthly."""
    out = purchases(customer_id)
    out = [p for p in out if p["gl_code"] != "4400"]
    for i, ym in enumerate(("2024-06", "2024-12", "2025-06", "2025-12")):
        out.append({"invoice_id": f"{customer_id}-lot-{i}", "customer_id": customer_id,
                    "invoice_date": f"{ym}-10", "amount": 180_000.0, "gl_code": "4400", "routed": True})
    return out


def test_a_years_materials_expense_is_that_years_materials_purchases():
    cid = "CUST-9320"
    books = generate_books(tenant("Kemi Retail Oy", cid=cid), lumpy_purchases(cid), STATEMENTS, SEASONALITY)
    for start, end in (("2024-05", "2025-05"), ("2025-05", "2026-05")):
        rows = [r for r in books["inventory"] if start <= r["month"] < end]
        assert round(sum(r["materials_expensed"] for r in rows), 2) == \
               round(sum(r["materials_purchased"] for r in rows), 2)


def test_materials_are_expensed_as_goods_are_sold_not_as_they_are_bought():
    cid = "CUST-9321"
    books = generate_books(tenant("Kemi Retail Oy", cid=cid), lumpy_purchases(cid), STATEMENTS, SEASONALITY)
    revenue = monthly(books["sales_invoices"])
    ratios = [r["materials_expensed"] / revenue[r["month"]] for r in books["inventory"]
              if "2024-05" <= r["month"] < "2025-05"]

    assert max(ratios) - min(ratios) < 1e-6


def test_stock_is_never_negative_and_adds_up():
    cid = "CUST-9322"
    books = generate_books(tenant("Kemi Retail Oy", cid=cid), lumpy_purchases(cid), STATEMENTS, SEASONALITY)
    stock = books["opening_balance"]["stock"]
    for r in books["inventory"]:
        stock = round(stock + r["materials_purchased"] - r["materials_expensed"], 2)
        assert r["closing_stock"] == pytest.approx(stock, abs=0.01)
        assert r["closing_stock"] >= 0


def test_opening_stock_is_at_least_the_industrys_days_of_stock():
    cid = "CUST-9323"
    bought = lumpy_purchases(cid)
    books = generate_books(tenant("Kemi Retail Oy", cid=cid), bought, STATEMENTS, SEASONALITY)
    year_one = sum(p["amount"] for p in bought if p["gl_code"] == "4400" and p["invoice_date"] < "2025-05")
    days = books["profile"]["inventory_days"]

    assert books["opening_balance"]["stock"] >= days / 365 * year_one - 0.01


def test_expensing_on_use_steadies_the_monthly_margin():
    cid = "CUST-9324"
    bought = lumpy_purchases(cid)
    books = generate_books(tenant("Kemi Retail Oy", cid=cid), bought, STATEMENTS, SEASONALITY)
    revenue, payroll = monthly(books["sales_invoices"]), monthly(books["payroll"], date="date")
    other = monthly([p for p in bought if p["gl_code"] != "4400"])
    materials_bought = monthly([p for p in bought if p["gl_code"] == "4400"])
    used = {r["month"]: r["materials_expensed"] for r in books["inventory"]}

    def spread(materials):
        return statistics.pstdev([100 * (revenue[m] - materials.get(m, 0) - other[m] - payroll[m]) / revenue[m]
                                  for m in sorted(revenue)])

    assert spread(used) < spread(materials_bought) / 3


def test_stock_bought_only_at_year_end_raises_the_opening_stock_and_says_so():
    # Sales start in May but the year's materials arrive in April: without
    # more opening stock, stock would be negative all year.
    cid = "CUST-9325"
    bought = [p for p in purchases(cid) if p["gl_code"] != "4400"] + [
        {"invoice_id": f"{cid}-lot-{y}", "customer_id": cid, "invoice_date": f"{y}-04-20",
         "amount": 360_000.0, "gl_code": "4400", "routed": True} for y in (2025, 2026)]
    books = generate_books(tenant("Kemi Retail Oy", cid=cid), bought, STATEMENTS, SEASONALITY)

    assert all(r["closing_stock"] >= 0 for r in books["inventory"])
    assert books["opening_balance"]["stock_raised_by"] > 0
