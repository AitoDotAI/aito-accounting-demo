"""A Swedish parent and a Swiss subsidiary, each in its own books (ADR 0037).

- `SE-PARENT` keeps its books on Fortnox, BAS kontoplan 2026, in SEK.
- `CH-SUB` keeps its books on Abacus, Schweizer Kontenrahmen KMU, in CHF.
- The UK subsidiary of ADR 0037 is not generated: its chart is not verified.

Each entity's ledger holds its third-party lines and its side of the
intercompany lines, written as its own system would: its own accounts, its
own currency, its own wording. The Swiss chart has no intercompany accounts,
so the subsidiary's intercompany lines sit on 1100/2000 next to its
customers and suppliers, as they do in practice.

Intercompany lines are generated in pairs, the seller's sale and the
buyer's purchase, by stated processes: the buyer books some days later at
that day's ECB rate; some purchases do not quote the seller's invoice
number; a few are booked as the wrong type, only in part, or (on the BAS
side) to the third-party accounts. Every rate without a published source is
in ASSUMPTIONS, named as one. The `true_*` and `planted` columns are for
measuring only and are never shown as findings.
"""

import hashlib
import random
from datetime import date, timedelta

from src.fx_rates import rate_on

MONTHS = [f"2025-{m:02d}" for m in range(1, 13)]
TWO_YEARS = [f"{y}-{m:02d}" for y in (2024, 2025) for m in range(1, 13)]
UK_GAP = ("UK subsidiary on Xero: not generated, because Xero's default UK chart is not verified "
          "(ADR 0037, sources table)")

MEMBERS = {
    "SE-PARENT": {"name": "Fjällvik Holding AB", "country": "SE", "system": "fortnox_bas", "currency": "SEK"},
    "CH-SUB": {"name": "Fjällvik Präzision AG", "country": "CH", "system": "abacus_kmu", "currency": "CHF"},
}

# Twelve groups shaped alike: an accounting firm's book of client groups
# (docs/notes/ic-recognition-preregistration.md). Group 0 is the group above.
FAMILIES = ["Fjällvik", "Björkudden", "Granlid", "Ekholm", "Strandvik", "Lövberg",
            "Myrås", "Tallbacka", "Vindö", "Hagaby", "Sjöhult", "Bergslund"]
FORMER_FAMILIES = ["Nordvik", "Östanå", "Furulund", "Askvik", "Ljungdal", "Hällnäs",
                   "Rosendal", "Kvarnby", "Solberga", "Norrby", "Åkerö", "Lindås"]
GROUPS = len(FAMILIES)

# How the other side's register holds a group member's name, condition D1 of
# the pre-registration. Illustrative assumptions, not measured; never quoted.
NAME_VARIANTS = {"exact": 0.55, "variant": 0.20, "short": 0.10, "former": 0.10, "typo": 0.05}
LONG_LEGAL_FORMS = {"AB": "Aktiebolag", "AG": "Aktiengesellschaft"}

ASSUMPTIONS = {
    "management_fee_sek": {"value": (110_000, 130_000), "source": "assumption",
                           "why": "a monthly fee for group services; no published figure for its size"},
    "software_recharge_sek": {"value": (15_000, 30_000), "source": "assumption",
                              "why": "group software licences recharged monthly at cost"},
    "engineering_services_chf": {"value": (8_000, 40_000), "source": "assumption",
                                 "why": "the subsidiary's engineering work for the parent, 1-3 invoices a month"},
    "loan_interest_sek": {"value": 20_000, "source": "assumption",
                          "why": "SEK 2m short-term loan to the subsidiary at 4%, interest invoiced quarterly"},
    "booking_lag_days": {"value": (0, 10), "source": "assumption",
                         "why": "the buyer books some days after the seller, so late lines cross a month end"},
    "unreferenced_share": {"value": 0.30, "source": "assumption",
                           "why": "purchases booked without quoting the seller's invoice number (ADR 0036)"},
    "type_mismatch_share": {"value": 0.04, "source": "assumption",
                            "why": "the buyer books the line as the wrong type, e.g. a fee as goods"},
    "partial_share": {"value": 0.04, "source": "assumption",
                      "why": "the buyer books only part of the invoice (50-90%), the rest disputed"},
    "misbooked_share": {"value": 0.05, "source": "assumption",
                        "why": "a BAS line booked to the third-party receivable/payable, not the group one"},
    "counterparty_reg_share": {"value": {"SE-PARENT": 0.9, "CH-SUB": 0.6}, "source": "assumption",
                               "why": "how often a line carries the counterparty's registration number"},
}

# (kind, seller, buyer, seller's account and balance account, buyer's account,
# buyer's account when booked as the wrong type, buyer's balance account)
FLOWS = {
    "management fee": ("SE-PARENT", "CH-SUB", "3562", "1560", "6500", "4200", "2000"),
    "cost recharge": ("SE-PARENT", "CH-SUB", "3562", "1560", "6570", "4200", "2000"),
    "services": ("CH-SUB", "SE-PARENT", "3400", "1100", "6550", "4010", "2460"),
    "loan interest": ("SE-PARENT", "CH-SUB", "8310", "1660", "6900", "6500", "2210"),
}
MISBOOKED_BALANCE = {"1560": "1510", "1660": "1510", "2460": "2440"}
TEXTS = {
    "management fee": ("Management fee {period}", "Konzernumlage {period}"),
    "cost recharge": ("Vidarefakturering licenser {period}", "Weiterbelastung Lizenzen {period}"),
    "services": ("Engineering services {period}", "Konstruktionsleistungen {period}"),
    "loan interest": ("Ränta koncernlån {period}", "Zins Konzerndarlehen {period}"),
}

# Third parties: (account, balance account, counterparty, text, monthly count, amount range).
THIRD_PARTIES = {
    "SE-PARENT": [
        ("3001", "1510", "{family} Bygg AB", "Försäljning", (1, 2), (20_000, 90_000)),
        ("3001", "1510", "Nordhamn Logistik AB", "Försäljning", (2, 4), (15_000, 120_000)),
        ("3001", "1510", "Ekbacken Fastigheter AB", "Försäljning", (1, 3), (10_000, 60_000)),
        ("3106", "1510", "Sörby Maschinen GmbH", "Försäljning varor EU", (1, 2), (30_000, 150_000)),
        ("4010", "2440", "Grossisten Norr AB", "Inköp handelsvaror", (2, 4), (20_000, 80_000)),
        ("5010", "2440", "Stadshus Fastigheter AB", "Lokalhyra", (1, 1), (68_000, 68_000)),
        ("6212", "2440", "Telia Sverige AB", "Mobiltelefoni", (1, 1), (3_000, 4_500)),
        ("6540", "2440", "Molnhallen IT AB", "IT-tjänster", (1, 2), (8_000, 25_000)),
        ("6530", "2440", "Revisionsbyrån Ek AB", "Redovisningstjänster", (1, 1), (12_000, 18_000)),
        ("6550", "2440", "Kvarn Konsult AB", "Konsultarvode", (0, 2), (15_000, 60_000)),
        ("5800", "2440", "Resebyrån Väst AB", "Resekostnader", (1, 3), (2_000, 14_000)),
    ],
    "CH-SUB": [
        ("3000", "1100", "Präzision Meier AG", "Lieferung", (1, 3), (8_000, 45_000)),
        ("3000", "1100", "Uhrenwerk Jura SA", "Lieferung", (2, 4), (5_000, 30_000)),
        ("3400", "1100", "Alpen Maschinenbau AG", "Dienstleistung", (1, 2), (4_000, 20_000)),
        ("4000", "2000", "Stahl Gerber AG", "Materialeinkauf", (2, 4), (6_000, 25_000)),
        ("6000", "2000", "Immobilien Zürich West AG", "Miete", (1, 1), (14_500, 14_500)),
        ("6570", "2000", "Datacenter Luzern AG", "Informatik", (1, 2), (1_500, 6_000)),
        ("6500", "2000", "Treuhand Keller GmbH", "Treuhand", (1, 1), (2_500, 4_000)),
        ("4400", "2000", "Ingenieurbüro Frei AG", "Fremdleistungen", (0, 2), (3_000, 15_000)),
        ("6400", "2000", "Energie Limmat AG", "Energie", (1, 1), (1_800, 3_500)),
    ],
}


def _rng(*parts: str) -> random.Random:
    return random.Random(int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:16], 16))


def luhn_check_digit(digits: list[int]) -> int:
    """The check digit Swedish identity and organisation numbers end in: weights 2,1,2,... over nine digits."""
    total = sum(sum(divmod(d * (2 if i % 2 == 0 else 1), 10)) for i, d in enumerate(digits))
    return (10 - total % 10) % 10


def swedish_org_number(rng: random.Random) -> str:
    """A well-formed, generated Swedish organisation number."""
    digits = [5, 5, 6] + [rng.randint(0, 9) for _ in range(6)]
    digits.append(luhn_check_digit(digits))
    text = "".join(map(str, digits))
    return f"{text[:6]}-{text[6:]}"


def swiss_uid(rng: random.Random) -> str:
    """A well-formed, generated Swiss UID (CHE, eight digits and a mod-11 check digit)."""
    while True:
        digits = [rng.randint(0, 9) for _ in range(8)]
        check = 11 - sum(d * w for d, w in zip(digits, (5, 4, 3, 2, 7, 6, 5, 4))) % 11
        if check == 10:
            continue
        text = "".join(map(str, digits)) + str(0 if check == 11 else check)
        return f"CHE-{text[:3]}.{text[3:6]}.{text[6:]}"


def _registration(name: str, country: str) -> str:
    rng = _rng("registration", name)
    return swedish_org_number(rng) if country == "SE" else swiss_uid(rng)


def _local_amount(invoice_amount: float, invoice_currency: str, currency: str, booked: date) -> float:
    """The invoice converted into the booking entity's currency at that day's ECB rates (via EUR)."""
    eur = invoice_amount / rate_on(invoice_currency, booked).units_per_eur
    return round(eur * rate_on(currency, booked).units_per_eur, 2)


def group_members(group: int) -> dict:
    """Group `group`'s two members, with the family name and the parent's former name."""
    family = FAMILIES[group]
    names = {"SE-PARENT": f"{family} Holding AB", "CH-SUB": f"{family} Präzision AG"}
    former = f"{FORMER_FAMILIES[group]} Invest AB"
    return {e: {**m, "name": names[e], "family": family, "former_name": former if e == "SE-PARENT" else None}
            for e, m in MEMBERS.items()}


def _register_name(member: dict, line_id: str) -> tuple[str, str]:
    """How the other side's register holds this member's name (condition D1), and which kind it is."""
    rng = _rng("register-name", line_id)
    draw, edge = rng.random(), 0.0
    for kind, share in NAME_VARIANTS.items():
        edge += share
        if draw < edge:
            break
    name = member["name"]
    if kind == "variant":
        legal = name.split()[-1]
        options = [_fold(name.rsplit(" ", 1)[0]).upper(), f"{name.rsplit(' ', 1)[0]} {LONG_LEGAL_FORMS[legal]}"]
        return rng.choice(options), kind
    if kind == "short":
        return member["family"], kind
    if kind == "former":
        # Only the parent was renamed; a line naming the subsidiary keeps its name.
        return (member["former_name"], kind) if member["former_name"] else (name, "exact")
    if kind == "typo":
        i = rng.randrange(1, len(member["family"]))
        return name[:i] + name[i + 1:], kind
    return name, kind


def _fold(text: str) -> str:
    """Diacritics folded, as a register exported without them would hold the name."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _line(entity_id, line_id, booked, account, balance, counterparty, country, text, invoice_currency,
          invoice_amount, amount_local, rng, invoice_number, truth, planted, members, group_id,
          role=None, registered_as=None) -> dict:
    """One ledger line. `registered_as` is the name the register shows, if not `counterparty`'s own."""
    with_reg = rng.random() < ASSUMPTIONS["counterparty_reg_share"]["value"][entity_id]
    member = members[entity_id]
    shown, kind = registered_as if registered_as else (counterparty, None)
    return {"line_id": line_id, "group_id": group_id, "entity_id": entity_id, "system": member["system"],
            "currency": member["currency"], "booked": booked.isoformat(), "invoice_number": invoice_number,
            "account_number": account, "balance_account": balance, "counterparty_name": shown,
            "counterparty_reg": _registration(counterparty, country) if with_reg else "",
            "text": text, "invoice_currency": invoice_currency, "invoice_amount": round(invoice_amount, 2),
            "amount_local": amount_local, "role": role,
            "true_ic_reference": truth[0], "true_ic_type": truth[1], "planted": planted,
            **({"planted_name": kind} if kind else {})}


def _invoices_this_month(kind: str, month: str, rng: random.Random) -> list[float]:
    if kind == "management fee":
        return [rng.uniform(*ASSUMPTIONS["management_fee_sek"]["value"])]
    if kind == "cost recharge":
        return [rng.uniform(*ASSUMPTIONS["software_recharge_sek"]["value"])]
    if kind == "services":
        return [rng.uniform(*ASSUMPTIONS["engineering_services_chf"]["value"]) for _ in range(rng.randint(1, 3))]
    return [ASSUMPTIONS["loan_interest_sek"]["value"]] if month[5:] in ("03", "06", "09", "12") else []


def _seed(group: int, *parts: str) -> random.Random:
    # Group 0 keeps the seeds of PR #110, so its lines are unchanged.
    return _rng(*parts) if group == 0 else _rng(f"group-{group}", *parts)


def _intercompany(month: str, group: int, names: str) -> list[dict]:
    lines, members = [], group_members(group)
    group_id, prefix = f"G{group:02d}", "" if group == 0 else f"G{group:02d}-"
    year = month[:4]
    for kind, (seller, buyer, s_account, s_balance, b_account, b_wrong, b_balance) in FLOWS.items():
        rng = _seed(group, "ic", kind, month)
        for n, amount in enumerate(_invoices_this_month(kind, month, rng)):
            reference = f"{prefix}IC-{kind[:3].upper()}-{month}-{n}"
            currency = members[seller]["currency"]
            issued = date.fromisoformat(f"{month}-{rng.randint(1, 28):02d}")
            low, high = ASSUMPTIONS["booking_lag_days"]["value"]
            booked = issued + timedelta(days=rng.randint(low, high))
            invoice_number = (f"F{rng.randint(10000, 99999)}" if seller == "SE-PARENT"
                              else f"RE-{year}-{rng.randint(1000, 9999)}")
            seller_text, buyer_text = TEXTS[kind] if seller == "SE-PARENT" else TEXTS[kind][::-1]
            period = month if kind != "loan interest" else f"Q{(int(month[5:]) - 1) // 3 + 1} {year}"

            seller_planted, buyer_planted = [], []
            seller_balance = s_balance
            if seller == "SE-PARENT" and rng.random() < ASSUMPTIONS["misbooked_share"]["value"]:
                seller_balance, seller_planted = MISBOOKED_BALANCE[s_balance], ["misbooked"]
            buyer_account, buyer_balance, booked_amount = b_account, b_balance, amount
            if rng.random() < ASSUMPTIONS["type_mismatch_share"]["value"]:
                buyer_account = b_wrong
                buyer_planted.append("type_mismatch")
            if rng.random() < ASSUMPTIONS["partial_share"]["value"]:
                booked_amount = amount * rng.uniform(0.5, 0.9)
                buyer_planted.append("partial")
            if buyer == "SE-PARENT" and rng.random() < ASSUMPTIONS["misbooked_share"]["value"]:
                buyer_balance = MISBOOKED_BALANCE[b_balance]
                buyer_planted.append("misbooked")
            text = buyer_text.format(period=period)
            if rng.random() < ASSUMPTIONS["unreferenced_share"]["value"]:
                buyer_planted.append("unreferenced")
            else:
                text = f"{text} {invoice_number}"

            truth = (reference, kind)
            seller_id, buyer_id = f"{reference}-S", f"{reference}-B"
            varied = names == "varied"
            lines.append(_line(seller, seller_id, issued, s_account, seller_balance, members[buyer]["name"],
                               members[buyer]["country"], f"{seller_text.format(period=period)} {invoice_number}",
                               currency, amount, round(amount, 2), rng, invoice_number, truth,
                               seller_planted, members, group_id, role="seller",
                               registered_as=_register_name(members[buyer], seller_id) if varied else None))
            lines.append(_line(buyer, buyer_id, booked, buyer_account, buyer_balance, members[seller]["name"],
                               members[seller]["country"], text, currency, booked_amount,
                               _local_amount(round(booked_amount, 2), currency, members[buyer]["currency"], booked),
                               rng, invoice_number, truth, buyer_planted, members, group_id, role="buyer",
                               registered_as=_register_name(members[seller], buyer_id) if varied else None))
    return lines


def _third_party(entity_id: str, month: str, group: int) -> list[dict]:
    members = group_members(group)
    member, lines = members[entity_id], []
    group_id, prefix = f"G{group:02d}", "" if group == 0 else f"G{group:02d}-"
    country = member["country"]
    for i, (account, balance, counterparty, text, count, (low, high)) in enumerate(THIRD_PARTIES[entity_id]):
        counterparty = counterparty.format(family=member["family"])
        rng = _seed(group, "third", entity_id, month, counterparty)
        for n in range(rng.randint(*count)):
            day = date.fromisoformat(f"{month}-{rng.randint(1, 28):02d}")
            amount = round(rng.uniform(low, high), 2)
            number = f"{counterparty[:3].upper()}-{rng.randint(10000, 99999)}"
            lines.append(_line(entity_id, f"{prefix}{entity_id}-{month}-{i:02d}-{n}", day, account, balance,
                               counterparty, country, f"{text} {number}", member["currency"], amount, amount,
                               rng, number, ("", "not intercompany"), [], members, group_id))
    return lines


def ledger_lines(group: int = 0, names: str = "exact", months: list[str] = MONTHS) -> list[dict]:
    """One group's ledger lines, intercompany and third-party, in booking order.

    `names` is "exact" (D0) or "varied" (D1: intercompany counterparties named as
    the other side's register holds them, at NAME_VARIANTS' illustrative rates).
    """
    if names not in ("exact", "varied"):
        raise ValueError(f"names must be 'exact' or 'varied', got {names!r}")
    lines = []
    for month in months:
        lines.extend(_intercompany(month, group, names))
        for entity_id in MEMBERS:
            lines.extend(_third_party(entity_id, month, group))
    return sorted(lines, key=lambda line: (line["booked"], line["line_id"]))
