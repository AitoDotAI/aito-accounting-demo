"""The two sides of an intercompany pair, compared in EUR (ADR 0037, section 2).

Each side is converted at the ECB reference rate of its own booking date,
as each entity's books record it. What remains between them splits into
two parts a consolidation team treats differently:

- the amount difference, in the invoice currency: the sides booked
  different amounts (a partial booking, a corrected invoice);
- the rate-date difference, in EUR: the same invoice converted on two
  different days. This is not an error, and the screen says so.
"""

from datetime import date

from src.fx_rates import rate_on, to_eur


def compare_in_eur(seller: dict, buyer: dict) -> dict:
    if seller["invoice_currency"] != buyer["invoice_currency"]:
        raise ValueError(f"{seller['line_id']} and {buyer['line_id']} quote different invoice currencies: "
                         f"{seller['invoice_currency']} and {buyer['invoice_currency']}")
    currency = seller["invoice_currency"]
    seller_eur = to_eur(seller["amount_local"], seller["currency"], date.fromisoformat(seller["booked"]))
    buyer_eur = to_eur(buyer["amount_local"], buyer["currency"], date.fromisoformat(buyer["booked"]))
    seller_rate = rate_on(currency, date.fromisoformat(seller["booked"])).units_per_eur
    buyer_rate = rate_on(currency, date.fromisoformat(buyer["booked"])).units_per_eur

    amount_difference = round(seller["invoice_amount"] - buyer["invoice_amount"], 2)
    rate_date_difference = buyer["invoice_amount"] / seller_rate - buyer["invoice_amount"] / buyer_rate
    return {"seller": seller_eur, "buyer": buyer_eur,
            "difference_eur": round(seller_eur["eur"] - buyer_eur["eur"], 2),
            "amount_difference": amount_difference, "amount_difference_currency": currency,
            "amount_difference_eur": round(amount_difference / seller_rate, 2),
            "rate_date_difference_eur": round(rate_date_difference, 2)}
