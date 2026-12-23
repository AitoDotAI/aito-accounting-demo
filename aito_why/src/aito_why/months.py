"""Months as "YYYY-MM" strings, and money in whole cents."""


def shift_month(month: str, delta: int) -> str:
    year, number = int(month[:4]), int(month[5:7])
    index = year * 12 + (number - 1) + delta
    return f"{index // 12}-{index % 12 + 1:02d}"


def cents(amount) -> int:
    # Sums are kept in whole cents, so a split adds up to the month's total
    # exactly rather than to within a rounding error.
    return int(round(float(amount) * 100))
