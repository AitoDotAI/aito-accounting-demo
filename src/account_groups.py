"""The CFO's first cut of spend: account groups above the individual accounts (ADR 0033).

The fixture's purchase accounts (the demo's own account codes, not a
national chart) on the cost lines a P&L reports. These are
the same lines ADR 0034 maps them to for the generated books, so the spend
view and the books agree. Capex (1600) is not spend and has no group here.
"""

ACCOUNT_GROUP = {
    "4100": "Materials and goods", "4400": "Materials and goods",
    "4600": "External services", "5400": "External services",
    "4500": "Other operating costs", "5100": "Other operating costs", "5200": "Other operating costs",
    "5300": "Other operating costs", "6100": "Other operating costs", "6200": "Other operating costs",
}


def account_group_of(gl_code: str) -> str:
    """The group of an operating account; an account with no group is an error, not "other"."""
    try:
        return ACCOUNT_GROUP[gl_code]
    except KeyError:
        raise ValueError(f"account {gl_code!r} has no account group (capex 1600 is not spend; "
                         f"known: {sorted(ACCOUNT_GROUP)})") from None
