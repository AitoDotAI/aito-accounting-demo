"""Spend by account group: the CFO's first cut, above the individual accounts (ADR 0033)."""

import pytest

from src.account_groups import ACCOUNT_GROUP, account_group_of


def test_each_operating_account_belongs_to_one_group():
    assert account_group_of("4400") == "Materials and goods"
    assert account_group_of("5400") == "External services"
    assert account_group_of("6100") == "Other operating costs"


def test_the_groups_are_the_cost_lines_the_books_use():
    # The same lines as ADR 0034's mapping of the fixture's accounts.
    assert set(ACCOUNT_GROUP.values()) == {"Materials and goods", "External services", "Other operating costs"}


def test_an_account_with_no_group_is_an_error_not_other_costs():
    with pytest.raises(ValueError, match="9999"):
        account_group_of("9999")


def test_capex_is_not_an_operating_group():
    with pytest.raises(ValueError):
        account_group_of("1600")
