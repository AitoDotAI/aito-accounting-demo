"""ECB reference rates: data, not a prediction (ADR 0037, section 4)."""

from datetime import date

import pytest

from src.fx_rates import rate_on, to_eur


def test_a_working_day_uses_that_days_published_rate():
    rate = rate_on("SEK", date(2025, 4, 17))

    assert (rate.units_per_eur, rate.rate_date, rate.carried_over) == (11.0278, date(2025, 4, 17), False)


def test_a_holiday_uses_the_last_rate_published_before_it_and_says_so():
    # Good Friday and Easter Monday 2025 are TARGET holidays: no ECB rate.
    rate = rate_on("CHF", date(2025, 4, 21))

    assert (rate.units_per_eur, rate.rate_date, rate.carried_over) == (0.9291, date(2025, 4, 17), True)


def test_the_euro_is_one_to_one():
    assert rate_on("EUR", date(2025, 4, 21)).units_per_eur == 1.0


def test_a_date_before_the_table_is_an_error_not_a_guess():
    with pytest.raises(ValueError, match="2024-11-29"):
        rate_on("SEK", date(2024, 11, 29))


def test_a_date_long_after_the_last_published_rate_is_an_error():
    with pytest.raises(ValueError, match="2026-04-01"):
        rate_on("SEK", date(2026, 4, 1))


def test_a_currency_not_in_the_table_is_an_error():
    with pytest.raises(ValueError, match="GBP"):
        rate_on("GBP", date(2025, 4, 17))


def test_converting_to_eur_names_the_rate_and_its_date():
    converted = to_eur(110278.0, "SEK", date(2025, 4, 18))

    assert converted["eur"] == 10000.0
    assert converted["rate"] == 11.0278 and converted["rate_date"] == "2025-04-17"
    assert converted["label"] == "ECB reference rate of 2025-04-17 (last published before 2025-04-18)"
