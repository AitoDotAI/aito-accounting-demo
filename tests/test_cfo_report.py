"""The CFO view's payload for one tenant and month (ADR 0033).

Uses a fake client: the arithmetic is tested in test_spend_report.py and
the `_relate` shape in test_unusual_this_month.py. This file checks how
they are put together, and that the planted effect in a test fixture is
found by both columns.
"""

import pytest

from src.cfo_report import build_report, driver_lines, tenant_invoices

TENANT = "CUST-9200"
REGULARS = ["Kesko Oyj", "Telia Finland Oyj", "Fazer Oy", "Elisa Oyj"]


def history():
    """A tenant with 30 invoices a month for 24 months. In 2026-03 (a test-only
    planted effect) a new vendor appears and bills 8 large invoices."""
    rows, n = [], 0
    year, month = 2024, 5
    for _ in range(24):
        ym = f"{year}-{month:02d}"
        for i in range(30):
            vendor = REGULARS[i % len(REGULARS)]
            rows.append({"invoice_id": f"INV-{n}", "customer_id": TENANT, "vendor": vendor,
                         "category": "supplies", "cost_centre": "CC-100", "gl_code": "4400",
                         "amount": 100.0, "invoice_date": f"{ym}-{i % 28 + 1:02d}"})
            n += 1
        if ym == "2026-03":
            for i in range(8):
                rows.append({"invoice_id": f"INV-{n}", "customer_id": TENANT, "vendor": "Uusi Toimittaja Oy",
                             "category": "services", "cost_centre": "CC-400", "gl_code": "5400",
                             "amount": 2500.0, "invoice_date": f"{ym}-15"})
                n += 1
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return rows


class FakeClient:
    def __init__(self, rows, total=None):
        self.rows = rows
        self.total = total
        self.relates = []

    def relate_features(self, table, population_where, target, relate_fields, limit=None):
        self.relates.append((population_where, target, relate_fields))
        field = relate_fields[0]
        value = {"vendor": "Uusi Toimittaja Oy", "cost_centre": "CC-400", "gl_code": "5400"}[field]
        return {"hits": [{"related": {field: value}, "lift": 7.5,
                          "fs": {"f": 8.0, "fOnCondition": 8.0, "fCondition": 38.0, "n": 728.0}}]}

    def search(self, table, where, limit=10):
        if table == "overrides":
            return {"hits": [], "total": 0}
        assert table == "invoices" and where == {"customer_id": TENANT}
        return {"hits": self.rows[:limit], "total": self.total if self.total is not None else len(self.rows)}


def test_a_truncated_invoice_fetch_fails_loudly():
    with pytest.raises(RuntimeError):
        tenant_invoices(FakeClient(history(), total=99999), TENANT)


def test_the_report_defaults_to_the_latest_month_when_it_is_coded():
    report = build_report(FakeClient(history()), TENANT)

    assert report["month"] == "2026-04"
    assert report["months_available"][-1] == "2026-04"
    assert report["default_month_basis"] is not None


def waiting_for_coding(rows, month, n):
    """`n` more invoices in `month` that no one has coded yet."""
    return rows + [{"invoice_id": f"PENDING-{month}-{i}", "customer_id": TENANT, "vendor": "Kesko Oyj",
                    "category": "supplies", "cost_centre": "CC-100", "gl_code": "4400", "routed": False,
                    "amount": 100.0, "invoice_date": f"{month}-20"} for i in range(n)]


def test_the_default_skips_months_whose_spend_is_mostly_uncoded():
    # As in the demo fixture: the last two months still wait for coding, so
    # their spend is partial and the latest month would open on a wrong number.
    rows = waiting_for_coding(waiting_for_coding(history(), "2026-04", 60), "2026-03", 40)

    report = build_report(FakeClient(rows), TENANT)

    assert report["month"] == "2026-02"
    assert "2026-04" in report["months_available"]
    assert "90%" in report["default_month_basis"]


def test_a_month_just_at_the_bar_counts_as_coded():
    # 30 coded + 3 waiting is 90.9% coded: over the bar.
    report = build_report(FakeClient(waiting_for_coding(history(), "2026-04", 3)), TENANT)

    assert report["month"] == "2026-04"


def test_a_month_picked_by_name_is_shown_even_when_mostly_uncoded():
    rows = waiting_for_coding(history(), "2026-04", 60)

    report = build_report(FakeClient(rows), TENANT, "2026-04")

    assert report["month"] == "2026-04"
    assert report["default_month_basis"] is None


def test_with_no_month_coded_enough_the_default_is_the_latest():
    rows = history()
    for month in sorted({r["invoice_date"][:7] for r in rows}):
        rows = waiting_for_coding(rows, month, 30)

    report = build_report(FakeClient(rows), TENANT)

    assert report["month"] == "2026-04"
    assert "no month" in report["default_month_basis"]


def test_the_planted_vendor_is_the_top_euro_driver_and_unusual():
    report = build_report(FakeClient(history()), TENANT, "2026-03")

    top = report["drivers"]["vendor"]["rows"][0]
    assert top["key"] == "Uusi Toimittaja Oy"
    assert top["change"] == 20000.0
    assert top["unusual"]["lift"] > 1


def test_drivers_without_a_lift_say_not_unusual():
    report = build_report(FakeClient(history()), TENANT, "2026-03")

    regular = next(r for r in report["drivers"]["vendor"]["rows"] if r["key"] == "Kesko Oyj")
    assert regular["unusual"] is None


def test_each_step_says_what_kind_of_answer_it_is():
    report = build_report(FakeClient(history()), TENANT, "2026-03")

    assert report["kinds"] == {
        "spend": "sum", "forecast": "arithmetic", "drivers": "sum",
        "unusual": "aito_relate", "lines": "aito_predict"}


def test_a_small_tenant_month_has_no_lift_and_asks_aito_nothing():
    rows = [r for r in history() if int(r["invoice_id"][4:]) % 5 == 0]  # 6 a month
    client = FakeClient(rows)

    report = build_report(client, TENANT, "2026-02")

    assert report["drivers"]["vendor"]["too_few_invoices"] is True
    assert client.relates == []


def test_driver_lines_checks_and_prices_the_lines(monkeypatch):
    monkeypatch.setattr("src.cfo_report.scan_invoice",
                        lambda client, inv: type("Flag", (), {"to_dict": lambda self, with_why=False: {"why": ["e"]}})())
    result = driver_lines(FakeClient(history()), TENANT, "2026-03", "vendor", "Uusi Toimittaja Oy")

    assert len(result["lines"]) == 8
    assert result["checked"] == 8
    assert result["at_stake"]["euros"] == 20000.0


def test_spend_counts_booked_invoices_and_names_the_pending_ones():
    # An invoice not yet coded is not booked to an account, so it is not in
    # the month's spend; the page says how many are waiting instead.
    rows = history()
    for r in rows:
        r["routed"] = True
    rows.append({"invoice_id": "PENDING-1", "customer_id": TENANT, "vendor": "Kesko Oyj",
                 "category": "supplies", "cost_centre": "CC-100", "gl_code": "4400",
                 "amount": 99999.0, "invoice_date": "2026-04-20", "routed": False})

    report = build_report(FakeClient(rows), TENANT, "2026-04")

    assert report["spend"]["spend"] == 3000.0
    assert report["pending"] == {"invoices": 1, "amount": 99999.0}


def test_without_the_v2_api_the_lift_column_says_so_and_asks_aito_nothing():
    # On v1, `$on` with a two-condition scope returns counts that do not
    # describe the month (probe run 51042679462), so no number is shown.
    client = FakeClient(history())

    report = build_report(client, TENANT, "2026-03", with_lift=False)

    assert client.relates == []
    assert report["drivers"]["vendor"]["lift_unavailable"] == "needs the Aito v2 API"
    assert report["drivers"]["vendor"]["rows"][0]["unusual"] is None


def many_vendors():
    """12 vendors with odd-cent amounts across two months: more than the 8 shown."""
    rows = []
    for v in range(12):
        for ym, amount in (("2026-02", 100.33 + v), ("2026-03", 117.01 + 3 * v)):
            rows.append({"invoice_id": f"{ym}-{v}", "customer_id": TENANT, "vendor": f"Vendor {v:02d}",
                         "category": "supplies", "cost_centre": "CC-100", "gl_code": "4400",
                         "amount": amount, "invoice_date": f"{ym}-10", "routed": True})
    return rows


def test_the_rows_shown_add_up_exactly_to_the_change():
    report = build_report(FakeClient(many_vendors()), TENANT, "2026-03", with_lift=False)

    rows = report["drivers"]["vendor"]["rows"]
    cents = sum(round(r["change"] * 100) for r in rows)
    assert cents == round(report["spend"]["previous_month"]["change"] * 100)


def test_the_drivers_beyond_the_first_eight_are_one_all_others_row():
    report = build_report(FakeClient(many_vendors()), TENANT, "2026-03", with_lift=False)

    rows = report["drivers"]["vendor"]["rows"]
    assert len(rows) == 9
    assert rows[-1]["key"] is None and rows[-1]["others"] == 4
    assert rows[-1]["unusual"] is None


def test_an_invoice_search_without_a_total_is_not_trusted():
    class NoTotal(FakeClient):
        def search(self, table, where, limit=10):
            return {"hits": self.rows}

    with pytest.raises(RuntimeError):
        tenant_invoices(NoTotal(history()), TENANT)


def test_each_line_says_what_an_assistant_would_do_and_the_month_sums_it(monkeypatch):
    flag = {"category": "gl_mismatch", "why_p": 0.9, "why_value": "5400", "why": []}
    monkeypatch.setattr("src.cfo_report.scan_invoice",
                        lambda client, inv: type("Flag", (), {"to_dict": lambda self, with_why=False: dict(flag)})())

    result = driver_lines(FakeClient(history()), TENANT, "2026-03", "vendor", "Uusi Toimittaja Oy")

    assert all(x["assistant"]["mode"] in ("act", "person") for x in result["lines"])
    # The 8 planted invoices are the same amount: one is real, 7 are likely duplicates.
    assert result["assistant_summary"]["person"]["lines"] == 7
    assert result["assistant_summary"]["act"]["lines"] == 1
    assert result["assistant_bars"] == {"gl_autofill": 0.85, "review": 0.50}


def test_the_change_splits_by_account_group_too_and_adds_up():
    report = build_report(FakeClient(history()), TENANT, "2026-03")

    groups = report["drivers"]["account_group"]
    assert {r["key"] for r in groups["rows"]} <= {"Materials and goods", "External services", "Other operating costs"}
    assert round(sum(r["change"] for r in groups["rows"]), 2) == report["spend"]["previous_month"]["change"]


def test_account_groups_carry_no_lift_and_say_where_it_is():
    report = build_report(FakeClient(history()), TENANT, "2026-03")

    assert report["drivers"]["account_group"]["lift_unavailable"] == "by account: see the Account tab"


def test_the_lines_behind_an_account_group_can_be_opened(monkeypatch):
    monkeypatch.setattr("src.cfo_report.scan_invoice", lambda client, inv: None)

    result = driver_lines(FakeClient(history()), TENANT, "2026-03", "account_group", "External services")

    assert result["lines"] and all(x["line"]["gl_code"] in ("4600", "5400") for x in result["lines"])


def test_an_account_group_opens_when_the_month_has_capex(monkeypatch):
    # A capex line has no account group, so the group filter must skip it,
    # not fail on it: the tenant in the demo books capex most months.
    monkeypatch.setattr("src.cfo_report.scan_invoice", lambda client, inv: None)
    rows = history() + [{"invoice_id": "INV-CAPEX", "customer_id": TENANT, "vendor": "Konepaja Oy",
                         "category": "equipment", "cost_centre": "CC-100", "gl_code": "1600",
                         "amount": 40000.0, "invoice_date": "2026-03-20"}]

    result = driver_lines(FakeClient(rows), TENANT, "2026-03", "account_group", "External services")

    assert result["total_lines"] == 8
    assert "INV-CAPEX" not in {x["line"]["invoice_id"] for x in result["lines"]}


def test_capex_stays_out_of_the_account_groups_and_the_groups_still_sum_to_the_change():
    rows = history() + [{"invoice_id": "INV-CAPEX", "customer_id": TENANT, "vendor": "Konepaja Oy",
                         "category": "equipment", "cost_centre": "CC-100", "gl_code": "1600",
                         "amount": 40000.0, "invoice_date": "2026-03-20"}]

    report = build_report(FakeClient(rows), TENANT, "2026-03")

    groups = report["drivers"]["account_group"]["rows"]
    assert report["spend"]["capex"] == 40000.0
    assert all(r["key"] is not None for r in groups)
    assert round(sum(r["change"] for r in groups), 2) == report["spend"]["previous_month"]["change"]
