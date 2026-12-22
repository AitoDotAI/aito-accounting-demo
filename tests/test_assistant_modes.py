"""What an assistant would do with each line, by the demo's existing thresholds (ADR 0033).

No new number is introduced: each mode is one of the bars the demo already
applies elsewhere, and says which.
"""

from src.assistant_modes import assistant_mode, assistant_summary
from src.formfill_service import PREDICT_FIELDS
from src.invoice_service import REVIEW_THRESHOLD


def item(category="gl_mismatch", why_p=0.9, overridden=False, flagged=True, amount=1000.0):
    flag = {"category": category, "why_p": why_p, "why_value": "5400"} if flagged else None
    return {"line": {"invoice_id": "INV-1", "amount": amount}, "flag": flag, "overridden": overridden}


GL_AUTOFILL = next(f["auto_prefill_threshold"] for f in PREDICT_FIELDS if f["field"] == "gl_code")


def test_a_confident_account_mismatch_is_one_the_assistant_would_fix():
    mode = assistant_mode(item(why_p=GL_AUTOFILL))

    assert mode["mode"] == "act"
    assert "Form Fill" in mode["because"]


def test_a_less_confident_mismatch_is_proposed_to_a_person():
    assert assistant_mode(item(why_p=GL_AUTOFILL - 0.01))["mode"] == "propose"
    assert assistant_mode(item(why_p=REVIEW_THRESHOLD))["mode"] == "propose"


def test_thin_evidence_stays_quiet():
    mode = assistant_mode(item(why_p=REVIEW_THRESHOLD - 0.01))

    assert mode["mode"] == "quiet"
    assert "review" in mode["because"]


def test_a_flag_that_is_not_about_the_account_always_goes_to_a_person():
    for category in ("unfamiliar", "fraud_signal", "approver", "amount_outlier"):
        assert assistant_mode(item(category=category, why_p=0.99))["mode"] == "person"


def test_a_likely_duplicate_always_goes_to_a_person():
    # Paying twice is money out: never automatic.
    assert assistant_mode(item(flagged=False), duplicate=True)["mode"] == "person"


def test_a_line_a_person_corrected_is_left_alone():
    assert assistant_mode(item(why_p=0.99, overridden=True))["mode"] == "quiet"


def test_a_line_that_fits_the_pattern_has_nothing_to_do():
    assert assistant_mode(item(flagged=False)) is None


def test_the_summary_counts_lines_and_euros_per_mode():
    items = [item(why_p=0.95, amount=100.0), item(why_p=0.6, amount=50.0),
             item(category="unfamiliar", amount=30.0), item(why_p=0.1, amount=5.0)]

    summary = assistant_summary(items, duplicate_ids=set())

    assert summary == {
        "act": {"lines": 1, "euros": 100.0}, "propose": {"lines": 1, "euros": 50.0},
        "person": {"lines": 1, "euros": 30.0}, "quiet": {"lines": 1, "euros": 5.0},
    }
