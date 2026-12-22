"""Entity charts of accounts and their mapping to the group chart (ADR 0037).

The base accounts are quoted from the verified published charts
(data/sources/charts/); what an entity adds on top is a customisation and
is labelled as one. The mapping history is what an accounting firm already
holds for its other client entities: the table the COA-mapping query will
learn from.
"""

import csv
from pathlib import Path

from data.charts_model import (
    GROUP_CHART,
    GROUP_MAPPING,
    account_features,
    base_chart,
    entity_chart,
    mapping_history,
)

SOURCES = Path(__file__).resolve().parent.parent / "data" / "sources" / "charts"


def test_every_base_account_maps_to_a_group_line():
    for system in ("fortnox_bas", "abacus_kmu"):
        for account in base_chart(system):
            assert GROUP_MAPPING[system][account["number"]] in GROUP_CHART, (system, account)


def test_the_base_names_are_the_published_names_exactly():
    for system, file in (("fortnox_bas", "bas_2026_subset.csv"), ("abacus_kmu", "kmu_school_subset.csv")):
        with open(SOURCES / file, newline="") as f:
            published = {r["number"]: r["name"] for r in csv.DictReader(f)}
        assert {a["number"]: a["name"] for a in base_chart(system)} == published


def test_the_swedish_chart_has_intercompany_accounts_and_they_map_to_intercompany_lines():
    mapping = GROUP_MAPPING["fortnox_bas"]
    assert (mapping["1560"], mapping["2460"], mapping["3562"]) == ("G1150", "G2050", "G3050")


def test_the_swiss_chart_has_no_intercompany_accounts_to_map():
    # The Schulkontenrahmen KMU has none: a Swiss entity's intercompany lines
    # sit in 1100/2000, which is what makes recognising them hard.
    assert not {"G1150", "G2050", "G3050"} & set(GROUP_MAPPING["abacus_kmu"].values())


def test_features_describe_the_account_without_its_answer():
    features = account_features("fortnox_bas", "6540", "IT-tjänster")

    assert features == {"system": "fortnox_bas", "country": "SE", "account_number": "6540",
                        "class_digit": "6", "group2": "65", "name": "IT-tjänster",
                        "normal_balance": "debit"}


def test_an_entity_customises_its_chart_and_says_which_accounts_are_its_own():
    chart = entity_chart("fortnox_bas", "SE-ENT-03")

    customised = [a for a in chart if a["customised"]]
    assert customised and len(customised) < len(chart)
    for a in customised:
        # A sub-account an entity adds keeps its base account's group line and
        # sits in the same two-digit group.
        assert a["group_account"] == GROUP_MAPPING["fortnox_bas"][a["based_on"]]
        assert a["account_number"][:2] == a["based_on"][:2]


def test_the_same_entity_gets_the_same_chart():
    assert entity_chart("abacus_kmu", "CH-ENT-07") == entity_chart("abacus_kmu", "CH-ENT-07")


def test_the_history_never_contains_the_held_out_entity():
    history = mapping_history(per_system=6, held_out={"SE-ENT-00", "CH-ENT-00"})

    assert {r["entity_id"] for r in history} & {"SE-ENT-00", "CH-ENT-00"} == set()
    assert {r["system"] for r in history} == {"fortnox_bas", "abacus_kmu"}


def test_customised_names_vary_as_a_bookkeepers_do():
    # Qualified ("Molntjänster AWS") and abbreviated names, so a new entity's
    # accounts are often named in a way the firm has not seen before.
    names = {a["name"] for a in mapping_history(per_system=30) if a["customised"]}

    assert len(names) >= 120
    assert any(n.split()[-1] in ("AWS", "Azure", "Malmö", "Basel", "extern") for n in names)
    # A qualifier fits its account: no rent account named after a cloud vendor.
    rents = [a["name"] for a in mapping_history(per_system=30) if a["customised"] and a.get("based_on") in ("5010", "6000")]
    assert not any(n.split()[-1] in ("AWS", "Azure", "Google", "Microsoft") for n in rents)
    phones = [a["name"] for a in mapping_history(per_system=30) if a["customised"] and a.get("based_on") == "6212"]
    assert not any(n.split()[-1] in ("AWS", "Azure", "Google", "Microsoft", "Atlassian") for n in phones)
    assert any("." in n.split()[0] for n in names)
