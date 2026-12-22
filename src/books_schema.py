"""Schemas for the books beyond spend and for consolidation (ADR 0034, 0035, 0036).

The tables `data/generate_books.py` and `data/generate_groups.py` write to
data/books/. They are built only when asked for (`./do v2-build --books`),
never by a default rebuild. A field that exists only to measure the
generated data, such as the true answer the intercompany matcher is scored
against, is in MEASURING_ONLY and never sent to Aito.
"""

def _col(kind: str, nullable: bool = False, link: str | None = None) -> dict:
    column = {"type": kind, "nullable": nullable}
    if link:
        column["link"] = link
    return column


CUSTOMER = _col("String", link="customers.customer_id")

BOOKS_SCHEMAS = {
    "profiles": {"type": "table", "columns": {
        "customer_id": CUSTOMER, "tol": _col("String"), "industry": _col("Text"),
        "size_class": _col("String"), "year": _col("String"), "source": _col("Text"),
        "purchase_pct": _col("Decimal"), "personnel_pct": _col("Decimal"),
        "personnel_pct_published": _col("Decimal"), "ebitda_pct": _col("Decimal"),
        "inventory_days": _col("Decimal")}},
    "opening_balances": {"type": "table", "columns": {
        "customer_id": CUSTOMER, "date": _col("String"), "cash": _col("Decimal"), "basis": _col("Text"),
        "stock": _col("Decimal"), "stock_raised_by": _col("Decimal")}},
    "sales_invoices": {"type": "table", "columns": {
        "sale_id": _col("String"), "customer_id": CUSTOMER, "buyer": _col("Text"),
        "buyer_business_id": _col("String"), "invoice_date": _col("String"), "amount": _col("Decimal")}},
    "receipts": {"type": "table", "columns": {
        "receipt_id": _col("String"), "customer_id": CUSTOMER,
        "sale_id": _col("String", link="sales_invoices.sale_id"), "date": _col("String"),
        "amount": _col("Decimal")}},
    "payroll": {"type": "table", "columns": {
        "entry_id": _col("String"), "customer_id": CUSTOMER, "date": _col("String"),
        "kind": _col("String"), "amount": _col("Decimal")}},
    "budgets": {"type": "table", "columns": {
        "customer_id": CUSTOMER, "month": _col("String"), "account_group": _col("String"),
        "amount": _col("Decimal")}},
    "inventory": {"type": "table", "columns": {
        "customer_id": CUSTOMER, "month": _col("String"), "materials_purchased": _col("Decimal"),
        "materials_expensed": _col("Decimal"), "closing_stock": _col("Decimal")}},
    "ic_group_members": {"type": "table", "columns": {
        "group_id": _col("String"), "customer_id": CUSTOMER, "role": _col("String")}},
    "intercompany_sales": {"type": "table", "columns": {
        "ic_reference": _col("String"), "group_id": _col("String"), "kind": _col("String"),
        "seller": _col("String", link="customers.customer_id"),
        "buyer": _col("String", link="customers.customer_id"),
        "month": _col("String"), "amount": _col("Decimal"), "booked": _col("String"),
        "description": _col("Text")}},
    "intercompany_purchases": {"type": "table", "columns": {
        "purchase_id": _col("String"), "group_id": _col("String"),
        # Null on a line booked without the seller's reference (ADR 0036).
        "kind": _col("String", nullable=True),
        "seller": _col("String", nullable=True, link="customers.customer_id"),
        "buyer": _col("String", link="customers.customer_id"),
        "amount": _col("Decimal"), "booked": _col("String"),
        "ic_reference": _col("String", nullable=True), "description": _col("Text")}},
    # The matcher's labelled training pairs (docs/notes/ic-matching-preregistration-2.md).
    "ic_pairs": {"type": "table", "columns": {
        "amount_diff": _col("String"), "lag": _col("String"), "same_kind": _col("String"),
        "name_overlap": _col("String"), "is_match": _col("Boolean")}},
}

# Parent-first: `receipts` links to `sales_invoices`; everything links to `customers`.
BOOKS_ORDER = ["profiles", "opening_balances", "sales_invoices", "receipts", "payroll", "budgets",
               "inventory", "ic_group_members", "intercompany_sales", "intercompany_purchases", "ic_pairs"]

MEASURING_ONLY = {"intercompany_purchases": {"true_reference"}}


def for_aito(table: str, rows: list[dict]) -> list[dict]:
    """Rows as Aito takes them: the schema's columns only, nulls only where allowed."""
    columns = BOOKS_SCHEMAS[table]["columns"]
    out = []
    for row in rows:
        kept = {name: row.get(name) for name in columns}
        missing = [n for n, c in columns.items() if kept[n] is None and not c["nullable"]]
        if missing:
            raise ValueError(f"{table}: {missing} missing in {row}")
        out.append(kept)
    return out
