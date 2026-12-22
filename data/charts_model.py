"""Entity charts of accounts and their mapping to one group chart (ADR 0037).

Two systems, each on its published national chart:

- `fortnox_bas`: a Swedish entity on Fortnox, BAS kontoplan 2026
  (data/sources/charts/bas_2026_subset.csv, quoted from bas.se);
- `abacus_kmu`: a Swiss entity on Abacus, Schweizer Kontenrahmen KMU,
  official school version (data/sources/charts/kmu_school_subset.csv,
  quoted from kmu.admin.ch).

Each entity takes most of its system's base accounts and adds a few of
its own (sub-accounts, renamed accounts, English names): those are
customisations, generated, and labelled `customised`. The group mapping
of every base account is written out below, account by account, so a
reader can check it. A customised account maps where its base account
does. The mapping history is what an accounting firm already holds for
its other client entities.
"""

import csv
import hashlib
import random
from pathlib import Path

CHARTS = Path(__file__).resolve().parent / "sources" / "charts"
SYSTEMS = {"fortnox_bas": ("SE", "bas_2026_subset.csv"), "abacus_kmu": ("CH", "kmu_school_subset.csv")}

GROUP_CHART = {
    "G1000": "Cash and bank", "G1100": "Trade receivables", "G1150": "Intercompany receivables",
    "G1200": "Other current receivables", "G1300": "Inventories", "G1500": "Fixed and financial assets",
    "G2000": "Trade payables", "G2050": "Intercompany payables", "G2100": "Tax and social liabilities",
    "G2200": "Other current liabilities and accruals",
    "G3000": "Revenue", "G3050": "Intercompany revenue", "G3100": "Other operating income",
    "G4000": "Cost of goods", "G4100": "External services",
    "G5000": "Personnel costs",
    "G6000": "Premises and energy", "G6100": "Office and administration", "G6200": "IT and telecom",
    "G6300": "Marketing and representation", "G6400": "Travel and vehicles",
    "G6500": "Insurance and fees", "G6600": "Professional services", "G6700": "Bank charges",
    "G7000": "Depreciation", "G8000": "Financial income", "G8100": "Financial expenses",
    "G8200": "Non-operating items", "G8900": "Income taxes",
}

# The firm's mapping of each base account (ADR 0037). Written out, not derived
# from number ranges, so every row can be checked against the account's name.
GROUP_MAPPING = {
    "fortnox_bas": {
        "1510": "G1100", "1560": "G1150", "1660": "G1150", "1910": "G1000", "1930": "G1000",
        "2440": "G2000", "2460": "G2050", "2610": "G2100", "2640": "G1200", "2710": "G2100",
        "2731": "G2100",
        "3001": "G3000", "3002": "G3000", "3004": "G3000", "3106": "G3000", "3540": "G3100",
        "3562": "G3050", "3740": "G3100",
        "4010": "G4000", "4600": "G4100",
        "5010": "G6000", "5060": "G6000", "5090": "G6000", "5410": "G6100", "5460": "G6100",
        "5800": "G6400", "5910": "G6300", "6071": "G6300", "6110": "G6100", "6212": "G6200",
        "6230": "G6200", "6250": "G6100", "6310": "G6500", "6530": "G6600", "6540": "G6200",
        "6550": "G6600", "6570": "G6700",
        "7010": "G5000", "7210": "G5000", "7510": "G5000", "7830": "G7000",
        "8310": "G8000", "8410": "G8100",
    },
    "abacus_kmu": {
        "1000": "G1000", "1020": "G1000", "1100": "G1100", "1176": "G1200", "1190": "G1200",
        "1200": "G1300", "1480": "G1500", "1520": "G1500",
        "2000": "G2000", "2200": "G2100", "2201": "G2100", "2208": "G2100", "2210": "G2200",
        "2270": "G2100", "2300": "G2200",
        "3000": "G3000", "3200": "G3000", "3400": "G3000", "3600": "G3100", "3800": "G3000",
        "4000": "G4000", "4200": "G4000", "4400": "G4100",
        "5000": "G5000", "5700": "G5000", "5800": "G5000", "5900": "G5000",
        "6000": "G6000", "6100": "G6100", "6200": "G6400", "6300": "G6500", "6400": "G6000",
        "6500": "G6100", "6570": "G6200", "6600": "G6300", "6700": "G6100", "6800": "G7000",
        "6900": "G8100", "6950": "G8000",
        "8000": "G8200", "8100": "G8200", "8900": "G8900",
    },
}

# Accounts whose normal balance is credit: liabilities, revenue, income.
_CREDIT = {
    "fortnox_bas": lambda n: n[0] in "23" or n.startswith("83"),
    "abacus_kmu": lambda n: n[0] in "23" or n in ("6950", "7000", "7500", "8100"),
}

# Sub-accounts an entity adds (customisations, generated): its base account
# and the names a bookkeeper would give it, in the system's language and in
# English, which some firms use.
CUSTOMISATIONS = {
    "fortnox_bas": {
        "6540": ["Molntjänster", "Programvarulicenser", "Webbhotell", "Cloud services", "Software licences"],
        "5010": ["Hyra lager", "Hyra kontor Göteborg", "Warehouse rent"],
        "6212": ["Mobilabonnemang", "Mobile phones"],
        "6550": ["Juridisk rådgivning", "Konsult IT", "Legal advice"],
        "4010": ["Inköp varor EU", "Inköp råvaror", "Purchases of goods"],
        "3001": ["Försäljning tjänster", "Försäljning webbshop", "Sales online"],
        "5800": ["Resor utrikes", "Hotell", "Travel abroad"],
        "7210": ["Löner tjänstemän Stockholm", "Salaries"],
    },
    "abacus_kmu": {
        "6570": ["Software-Lizenzen", "Cloud-Dienste", "IT-Support extern", "Software licences"],
        "6000": ["Miete Lager", "Miete Büro Zürich", "Office rent"],
        "6500": ["Büromaterial", "Porto", "Telefon", "Office supplies"],
        "4200": ["Warenaufwand EU", "Einkauf Handelsware", "Purchases of goods"],
        "3400": ["Beratungserlöse", "Serviceerlöse", "Consulting revenue"],
        "6200": ["Reisespesen", "Fahrzeugaufwand", "Travel expenses"],
        "5000": ["Löhne Verwaltung", "Löhne Verkauf", "Salaries"],
        "6600": ["Online-Werbung", "Messen", "Marketing"],
    },
}
# How bookkeepers vary a sub-account's name (customisation, generated): a
# qualifier for the vendor, site or kind, and abbreviation of the first word.
# Qualifiers fit the account: a vendor for IT, a site for rent and salaries,
# something generic otherwise.
VENDORS = ["AWS", "Azure", "Google", "Microsoft", "Atlassian"]
SITES = {"fortnox_bas": ["Stockholm", "Göteborg", "Malmö", "Uppsala"], "abacus_kmu": ["Zürich", "Basel", "Bern", "Luzern"]}
GENERIC = ["extern", "intern", "EU", "övrigt"], ["extern", "intern", "EU", "übrige"]
TELECOM = ["Telia", "Tele2", "Telenor"]
VENDOR_BASES = {"6540", "6570"}
SITE_BASES = {"5010", "7210", "6000", "5000"}


def _qualifiers(system: str, parent: str) -> list[str]:
    if parent in VENDOR_BASES:
        return VENDORS
    if parent == "6212":
        return TELECOM
    if parent in SITE_BASES:
        return SITES[system]
    return GENERIC[0] if system == "fortnox_bas" else GENERIC[1]
QUALIFIED_SHARE, ABBREVIATED_SHARE = 0.5, 0.2
CUSTOMISED_PER_ENTITY = (3, 8)
# How an entity numbers its own sub-accounts. "drift" (the default): each
# entity picks free numbers its own way, mostly in the parent's hundred and
# sometimes anywhere in the same class, so a number can mean different
# things in different entities, as between real companies.
# "sequential": the first free number after the parent, which is what
# docs/notes/coa-mapping-result.md was measured with; there the number itself
# carried the answer across entities.
SAME_HUNDRED_SHARE = 0.7
# Share of drift-numbered sub-accounts put on a standard number this entity
# does not use: the same number then means one thing here and another in
# the entities that keep the standard account.
REUSE_SHARE = 0.25
KEPT_SHARE = (0.75, 0.95)


def _rng(*parts: str) -> random.Random:
    return random.Random(int(hashlib.sha256(":".join(parts).encode()).hexdigest()[:16], 16))


def _vary(rng: random.Random, qualifiers: list[str], name: str) -> str:
    words = name.split()
    if rng.random() < ABBREVIATED_SHARE and len(words[0]) > 6:
        words[0] = words[0][:rng.randint(4, 6)] + "."
    if rng.random() < QUALIFIED_SHARE:
        words.append(rng.choice(qualifiers))
    return " ".join(words)


def base_chart(system: str) -> list[dict]:
    with open(CHARTS / SYSTEMS[system][1], newline="") as f:
        return [{"number": r["number"], "name": r["name"]} for r in csv.DictReader(f)]


def account_features(system: str, number: str, name: str) -> dict:
    """What a mapper can see about an account; never its group line."""
    return {"system": system, "country": SYSTEMS[system][0], "account_number": number,
            "class_digit": number[0], "group2": number[:2], "name": name,
            "normal_balance": "credit" if _CREDIT[system](number) else "debit"}


def entity_chart(system: str, entity_id: str, numbering: str = "drift", seed: str = "") -> list[dict]:
    """An entity's chart: most base accounts, plus its own customisations.

    `seed` gives a fresh draw of every entity (for a new pre-registration);
    the default "" reproduces every earlier run.
    """
    rng = _rng(system, entity_id) if not seed else _rng(seed, system, entity_id)
    base = base_chart(system)
    share = rng.uniform(*KEPT_SHARE)
    kept = [a for a in base if rng.random() < share]
    chart = [{"entity_id": entity_id, **account_features(system, a["number"], a["name"]),
              "group_account": GROUP_MAPPING[system][a["number"]], "customised": False, "based_on": None}
             for a in kept]
    # Numbers this entity already uses. A standard account the entity dropped
    # is free to reuse for something else, as companies do (drift numbering);
    # the sequential numbering keeps clear of every standard number.
    used = {a["number"] for a in (base if numbering == "sequential" else kept)}
    bases = sorted(CUSTOMISATIONS[system])
    for _ in range(rng.randint(*CUSTOMISED_PER_ENTITY)):
        parent = rng.choice(bases)
        name = _vary(rng, _qualifiers(system, parent), rng.choice(CUSTOMISATIONS[system][parent]))
        dropped = sorted(a["number"] for a in base if a["number"] not in used and a["number"][0] == parent[0])
        if numbering == "drift" and dropped and rng.random() < REUSE_SHARE:
            number = rng.choice(dropped)
        else:
            number = _sub_account_number(rng, parent, used, numbering)
        if number is None:
            continue
        used.add(number)
        chart.append({"entity_id": entity_id, **account_features(system, number, name),
                      "group_account": GROUP_MAPPING[system][parent], "customised": True, "based_on": parent})
    return sorted(chart, key=lambda a: a["account_number"])


def _sub_account_number(rng: random.Random, parent: str, used: set[str], numbering: str) -> str | None:
    if numbering == "sequential":
        free = [str(int(parent) + d) for d in range(1, 10) if str(int(parent) + d) not in used]
        return free[0] if free else None
    if numbering != "drift":
        raise ValueError(f"numbering must be 'drift' or 'sequential', got {numbering!r}")
    base = int(parent)
    span = (base // 100 * 100, 100) if rng.random() < SAME_HUNDRED_SHARE else (base // 1000 * 1000, 1000)
    free = [str(n) for n in range(span[0], span[0] + span[1]) if str(n) not in used]
    return rng.choice(free) if free else None


def mapping_history(per_system: int = 12, held_out: set[str] = frozenset(),
                    numbering: str = "drift", seed: str = "") -> list[dict]:
    """The firm's already-mapped entities, without the held-out ones."""
    rows = []
    for system, (country, _) in SYSTEMS.items():
        for i in range(per_system):
            entity_id = f"{country}-ENT-{i:02d}"
            if entity_id not in held_out:
                rows.extend(entity_chart(system, entity_id, numbering, seed))
    return rows
