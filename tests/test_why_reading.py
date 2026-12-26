"""`$why` propositions that are not plain statements: `$not`, `$on`, `$or`.

An absent word drawn as a chip would read as a present one, so these are
read out as a sentence.
"""

from src.invoice_service import _collect_props
from src.why_reading import is_plain, read


def _not(word):
    return {"$not": {"text": {"$match": word}}}


def _match(word):
    return {"text": {"$match": word}}


TWO_ABSENT_ONE_HELD = {"$on": [{"$and": [_not("reset"), _not("link")]}, _match("password")]}
THREE_ABSENT_TWO_HELD = {"$on": [{"$and": [_not("w4"), _not("w1"), _not("w2")]},
                                 {"$or": [_match("w0"), _match("w3")]}]}


def test_absent_words_although_one_word_is_held():
    assert read(TWO_ABSENT_ONE_HELD) == (
        "text contains neither reset nor link, although it contains password")


def test_several_held_words():
    assert read(THREE_ABSENT_TWO_HELD) == (
        "text contains none of w4, w1 or w2, although it contains w0 or w3")


def test_not_alone():
    assert read(_not("reset")) == "text does not contain reset"
    assert read({"text": {"$not": {"$match": "reset"}}}) == "text does not contain reset"


def test_unknown_operator_is_shown_as_text():
    prop = {"$near": {"text": "reset"}}
    assert read(prop) == '{"$near": {"text": "reset"}}'
    assert read({"$not": prop}) == 'not ({"$near": {"text": "reset"}})'
    assert read({"text": {"$fuzzy": "reset"}}) == '{"text": {"$fuzzy": "reset"}}'


def test_not_both_is_not_neither():
    assert read({"$not": {"$and": [_match("a"), _match("b")]}}) == "not (text contains a and b)"


def test_only_statements_that_hold_as_written_are_plain():
    assert is_plain(_match("password"))
    assert is_plain({"$and": [_match("a"), {"vendor": "X"}]})
    for prop in (_not("reset"), TWO_ABSENT_ONE_HELD, {"$or": [_match("a"), _match("b")]},
                 {"text": {"$not": {"$match": "a"}}}, {"$and": [_match("a"), _not("b")]}):
        assert not is_plain(prop), prop


def test_invoice_service_gives_one_sentence_entry():
    out: list[dict] = []
    _collect_props(TWO_ABSENT_ONE_HELD, out)
    assert out == [{"field": "text", "value": "", "fields": ["text"],
                    "text": "text contains neither reset nor link, although it contains password"}]
    out = []
    _collect_props({"vendor": {"$not": "Kesko"}}, out)
    assert [p["text"] for p in out] == ["vendor is not Kesko"]


def test_the_tenant_scope_is_left_out_of_the_sentence():
    out: list[dict] = []
    _collect_props({"$on": [_not("reset"), {"customer_id": "CUST-0000"}]}, out)
    assert [p["text"] for p in out] == ["text does not contain reset"]


def test_not_over_two_comparisons_is_not_both():
    prop = {"$not": {"amount": {"$gte": 10, "$lt": 50}}}
    assert read(prop) == "not (amount ≥ 10 and amount < 50)"


def test_not_over_two_fields_is_not_both():
    prop = {"$not": {"text": {"$match": "a"}, "vendor": "X"}}
    assert read(prop) == "not (text contains a and vendor is X)"


def test_it_replaces_only_a_leading_field_name():
    prop = {"$on": [{"$not": {"amount": 5}}, {"$not": {"amount": {"$gt": 3}}}]}
    assert read(prop) == "amount is not 5, although not (amount > 3)"


def test_nested_or():
    prop = {"$or": [{"$or": [_match("a"), _match("b")]}, _match("c")]}
    assert read(prop) == "text contains a, b or c"


def test_numeric_and_starts_with_are_known():
    assert is_plain({"quantity": {"$numeric": 6}})
    assert read({"quantity": {"$numeric": 6}}) == "quantity is 6"
    assert read({"$not": {"name": {"$startsWith": "Ko"}}}) == "name does not start with Ko"


def test_a_group_keeps_its_is_and_comparison_parts():
    out: list[dict] = []
    _collect_props({"$group": [{"vendor": {"$has": "Kesko"}}, {"category": {"$is": "food"}},
                               {"amount": {"$gte": 10, "$lt": 50}}, {"quantity": {"$numeric": 6}}]}, out)
    assert [(p["field"], p.get("text", p["value"])) for p in out] == [
        ("vendor", "Kesko"), ("category", "food"),
        ("amount", "amount ≥ 10 and amount < 50"), ("quantity", "6")]
