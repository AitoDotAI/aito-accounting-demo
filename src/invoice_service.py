"""Invoice processing service — predictions and rule matching.

Orchestrates the hybrid rules + Aito architecture:
  1. Check if a hardcoded rule matches (high-confidence known patterns)
  2. If no rule, ask Aito to predict GL code and approver
  3. If Aito confidence is below threshold, flag for human review

Returns top-3 alternatives with $why explanations for each prediction,
so the UI can show dropdown alternatives and explain why Aito chose
each value.
"""

from dataclasses import dataclass, field

from src.aito_client import AitoClient, AitoError
from src.employee_directory import resolve, tenant_employee_names
from src.why_reading import fields_of, is_plain, read

REVIEW_THRESHOLD = 0.50

# Account names as a Finnish bookkeeper writes them. The codes are
# illustrative, not the Liikekirjuri numbering (see frontend/lib/gl-labels.ts,
# which must stay in sync).
GL_LABELS = {
    "1600": "Koneet ja kalusto",
    "4100": "Tavaraostot",
    "4400": "Aineet ja tarvikkeet",
    "4500": "Toimistokulut",
    "4600": "Rahti- ja kuljetuskulut",
    "5100": "Toimitilakulut",
    "5200": "Korjaus- ja huoltokulut",
    "5300": "Vakuutusmaksut",
    "5400": "Asiantuntijapalvelut",
    "6100": "IT- ja ohjelmistokulut",
    "6200": "Puhelin- ja tietoliikennekulut",
}


# `approver` holds an employee_id and links to `employees`, so a predict
# on it enumerates candidates from the linked table and
# `approver.customer_id` confines them to this tenant. That replaces an
# earlier stop-gap which filtered the alternatives list to values the
# tenant had used before.
#
# The stop-gap could not have been made correct. Approver was stored as a
# NAME, and 42% of employee names are shared between tenants, so a name
# the tenant genuinely uses still pooled every same-named approver's
# history: only 12 of the 645 rows behind "Matti Niemi" were CUST-0000's.
# Filtering the list hid foreign names while leaving the statistics behind
# a familiar one contaminated. See
# docs/notes/approver-pools-other-tenants-evidence.md.
#
# gl_code and cost_centre are deliberately NOT scoped this way: a chart of
# accounts is a shared vocabulary, and a GL the tenant has not used yet is
# a legitimate suggestion rather than a leak.
def _names_from_hits(hits: list[dict]) -> dict[str, str]:
    """employee_id -> name, read off the predict hits themselves.

    A predict on a linked field returns rows of the linked table, so the
    name arrives with the prediction. Empty when the hits carry no `name`
    — an older deploy, or a target that is not a link — and the caller
    falls back to fetching the roster.
    """
    return {h["feature"]: h["name"]
            for h in hits if h.get("feature") and h.get("name")}


def _extract_alternatives(hits: list[dict], label_map: dict | None = None,
                          label_replaces_value: bool = False) -> list[dict]:
    """Extract top-3 alternatives from Aito _predict hits.

    Each alternative includes the value, display label, confidence,
    and $why explanation factors.

    `label_replaces_value` distinguishes the two kinds of label map. A GL
    code is shown ALONGSIDE its meaning ("4400 - Office supplies") because
    the code is what an accountant works with. An employee_id is an
    internal key nobody wants to read, so its name replaces it outright.
    """
    alts = []
    for hit in hits[:3]:
        value = hit.get("feature", "")
        display = value
        if label_map and value in label_map:
            display = label_map[value] if label_replaces_value else f"{value} \u2013 {label_map[value]}"

        why_factors = _extract_why_factors(hit.get("$why"))

        alts.append({
            "value": value,
            "display": display,
            "confidence": round(hit.get("$p", 0), 4),
            "why": why_factors,
        })
    return alts


def _extract_why_factors(why: dict | None) -> list[dict]:
    """Extract human-readable factors from Aito $why structure.

    Aito $why is nested: {type: "product", factors: [...]} where each
    factor may be a lift on a proposition like
    `{vendor: {$has: "Kesko"}}`. With `highlight` requested in the
    select, factors on Text fields also carry an `highlight` array
    of `{field, highlight: "matched <mark>tokens</mark>"}`.

    We preserve the per-factor *grouping* -- a single factor may
    correspond to a conjunction across multiple fields ($and) -- so
    the UI can render "When description is <mark>...</mark> and
    category is <mark>...</mark>" as one card with one lift.

    Returns a list of factor dicts:
        {type: "base", base_p: 0.46, target_value: "..."}        # base probability
        {type: "pattern", lift: 2.0, propositions: [             # one pattern card
            {field: "description", highlight: "Monthly <mark>...</mark>"},
            {field: "category", value: "telecom"},
        ]}

    Linked-field factors (customer_id.name, customer_id.size_tier,
    customer_id.customer_id) are dropped: every query already filters
    on customer_id, so those propositions are restating the scope, not
    explaining the prediction.
    """
    if not why or not isinstance(why, dict):
        return []

    out: list[dict] = []
    _walk_why_grouped(why, out)
    # Order: base first, then patterns by descending |lift - 1|. Top 5
    # so a noisy long tail of small lifts doesn't fill the popup.
    base = [f for f in out if f.get("type") == "base"]
    normalizers = [f for f in out if f.get("type") == "normalizer"]
    patterns = [f for f in out if f.get("type") == "pattern"]
    patterns.sort(key=lambda f: abs(f.get("lift", 1) - 1), reverse=True)
    kept = base + normalizers + patterns[:5]

    # Everything the pruning above removed, as one multiplier, so the chain
    # the panel prints still equals the probability it is printed under.
    #
    # Four filters drop factors: near-1.0 normalizers, near-1.0 lifts,
    # propositions that only restate the customer scope, and this top-5
    # truncation. Each is defensible on its own -- a long tail of 1.02x
    # lifts is noise, not evidence -- but the UI multiplied what survived
    # and presented the result as an equation. On a live CUST-0000 match
    # that read:
    #
    #   0.003% x 2.85 x 3.23 x 11.14 x 6.44 x 4.10 x 1.86 x 1.32 -> 19.6%
    #
    # under a 95% match, because three of Aito's eight lift factors were
    # not in the product. Aito's own tree reconciles exactly (ratio
    # 1.0000000000, verified on that same match), so the gap was entirely
    # ours.
    #
    # Emitted as a `normalizer` rather than a new type so every existing
    # renderer folds it into the model-terms line it already draws.
    residual = _residual_multiplier(why, kept)
    if residual is not None:
        normalizers = normalizers + [residual]
        kept = base + normalizers + patterns[:5]
    return kept


def _tree_product(node: dict) -> float:
    """The product of every factor in Aito's `$why` tree.

    Aito's decomposition is complete -- this equals the hit's `$p` to full
    precision -- so it is the number our pruned chain has to reach.
    """
    if node.get("type") == "product":
        total = 1.0
        for factor in node.get("factors") or []:
            total *= _tree_product(factor)
        return total
    return float(node.get("value", 1) or 1)


def _residual_multiplier(why: dict, kept: list[dict]) -> dict | None:
    """One factor standing for everything pruning dropped, or None.

    None when the kept factors already account for the tree (within 1%),
    which is the common case for invoice prediction, where there are few
    enough factors that nothing is pruned.
    """
    full = _tree_product(why)
    shown = 1.0
    for f in kept:
        if f.get("type") == "base":
            shown *= float(f.get("base_p", 0) or 0)
        elif f.get("type") == "normalizer":
            shown *= float(f.get("multiplier", 1) or 1)
        elif f.get("type") == "pattern":
            shown *= float(f.get("lift", 1) or 1)
    if shown <= 0 or full <= 0:
        return None
    ratio = full / shown
    if abs(ratio - 1.0) < 0.01:
        return None
    return {
        "type": "normalizer",
        "name": "other factors",
        "multiplier": float(f"{ratio:.4g}"),
    }


# A linkedPrior is shown only beside a lift at least this far from 1, either way.
PRIOR_MIN_LIFT = 1.2


def _linked_priors(node: dict) -> list[dict]:
    """What a lift was smoothed toward, from Aito's linkedPrior (ADR 0031).

    A lift may carry `prior: {type: linkedPrior, factors: [...]}`. Per the
    2.11.6 code (inference-v2.md #why-target-prior), these factors are the
    SMOOTHING TARGET: each is the lift between the predicted value and a
    property of a linked row, across all rows. The shown lift is the row's
    own evidence pulled toward that target and shrunk toward 1. The factors
    are not terms in $p, so they must never be presented as evidence.

    Two kinds come back:

    - input side, a path through a link in `where`, such as
      `vendor_business_id.industry`: what the vendor IS, from its PRH
      company record;
    - target side, a bare column of the predicted row, such as
      `department`: what the predicted person is.

    `customer_id.*` priors are left out. With the tenant as evidence they
    come from the cross-tenant leak (ADR 0030), so they are not a reason to
    show.
    """
    prior = node.get("prior") or {}
    if prior.get("type") != "linkedPrior":
        return []
    priors = []
    for factor in prior.get("factors") or []:
        for field, cond in (factor.get("proposition") or {}).items():
            if field == "customer_id" or field.startswith("customer_id."):
                continue
            if field.startswith("$"):
                # A negation such as {"$not": {"role": "Director"}}: "is not
                # a Director" is no property to show, and as a chip it
                # would read as if she were one.
                continue
            value = cond.get("$has") if isinstance(cond, dict) else cond
            priors.append({"field": field, "value": str(value),
                           "lift": float(f"{float(factor.get('value', 1)):.4g}")})
    return priors


def _walk_why_grouped(node: dict, out: list[dict]) -> None:
    """Walk the $why tree and emit one entry per top-level factor.

    Aito $why shape (verified against the live API with
    select: [..., {"$why": {"highlight": {"posPreTag": ..., "posPostTag": ...}}}]):

      relatedPropositionLift = {
        type: "relatedPropositionLift",
        value: <lift>,
        proposition: {<field>: {$has: <value>}}                     # single
                  or {$and: [{<f1>: {$has: ...}}, {<f2>: {$has: ...}}, ...]}
        highlight: [
          {field: "$context.<fieldname>",                           # NOT "invoices.<x>"
           highlight: "<full original text with <mark> around matched tokens>",
           score: <float>},
          ...
        ]
      }

    The `highlight` array is per-field (not per-proposition), and
    each entry's `highlight` string is the FULL value of that field
    in the request, with the matched tokens wrapped in mark tags.
    Multiple `$has` propositions on the same field collapse into
    ONE highlight entry with all matched tokens marked inside the
    same context string.

    We emit:
      {type: "base", base_p: float, target_value: str}
      {type: "pattern", lift: float,
        highlights: [{field, html}, ...]   # when Aito returned highlights
        propositions: [{field, value}, ...]} # always, as a fallback for fields without highlights

    customer_id and customer_id.* propositions/highlights are dropped:
    every query already filters on customer_id, so those factors are
    just restating the scope.
    """
    t = node.get("type")
    if t == "baseP":
        prop = node.get("proposition", {})
        base_p = float(node.get("value", 0) or 0)
        target_value = None
        for _f, cond in prop.items():
            if isinstance(cond, dict) and "$has" in cond:
                target_value = str(cond["$has"])
                break
        # Do NOT round to a fixed number of decimals. A GL-code base rate
        # is ~0.46 and survives, but predicting a link target such as
        # `invoice_id` has a base rate near 1/128000 — round(…, 4) turns
        # that into exactly 0.0, so the popup showed "0%" and the factor
        # chain started from a literal zero. Significant figures keep both
        # readable; the UI decides how to render a very small value.
        out.append({
            "type": "base",
            "base_p": float(f"{base_p:.4g}"),
            "target_value": target_value,
        })
    elif t in ("normalizer", "calibration", "composition"):
        # Model terms that multiply the chain but carry no proposition:
        # `normalizer` (exclusiveness, trueFalseExclusiveness), `calibration`
        # (rowCap), and `composition` (nameBoost).
        #
        # All three were dropped, and the chain the UI printed was short by
        # their product. `composition:nameBoost` is the one that mattered:
        # it is new in 2.8.1, carries 28.4x on the payment-matching row that
        # exposed this, and its absence is why the panel showed 3.5% under a
        # 99.7% match. With every term included the tree reconciles exactly
        # --  base 2.384e-05 x ... x 28.378 = 0.9974318446 = $p, ratio
        # 1.0000000000 -- so $why IS a complete decomposition and the walk
        # was the incomplete part.
        #
        # Emit unknown multiplier types rather than skipping them: a factor
        # we do not recognise is exactly the kind we cannot afford to drop
        # silently, which is how 2.8.1 broke this in the first place.
        value = float(node.get("value", 1) or 1)
        if abs(value - 1.0) >= 0.05:
            out.append({
                "type": "normalizer",
                "name": str(node.get("name") or t),
                "multiplier": float(f"{value:.4g}"),
            })
    elif t == "relatedPropositionLift":
        lift = float(node.get("value", 0) or 0)
        # Drop noise: lifts close to 1.0 contribute nothing.
        if abs(lift - 1.0) < 0.05:
            return

        # 1. Flatten propositions (handles $and).
        propositions: list[dict] = []
        _collect_props(node.get("proposition", {}), propositions)
        # Drop customer_id-scope propositions.
        propositions = [
            p for p in propositions
            if p["field"] != "customer_id"
            and not p["field"].startswith("customer_id.")
        ]
        if not propositions:
            return  # Entire factor was customer_id scope -- nothing left to show.

        # 2. Highlights, keyed by field. Strip the "$context." prefix
        # and skip customer_id-scoped highlights.
        highlights: list[dict] = []
        for h in node.get("highlight") or []:
            field = h.get("field", "")
            if field.startswith("$context."):
                field = field[len("$context."):]
            if field == "customer_id" or field.startswith("customer_id."):
                continue
            html = h.get("highlight", "")
            if not html:
                continue
            # An "highlight" with no <mark> in it is the whole field value
            # with nothing marked -- it says which field matched but not
            # WHICH PART, so it is strictly less informative than the
            # proposition we already have. Aito returns these for some
            # tokens (`PVM`, `RELAX`), and rendering them produced several
            # cards showing the identical full description with different
            # lifts, which reads as a duplicate rather than as different
            # evidence. Fall through to the proposition instead.
            if "<mark>" not in html:
                continue
            highlights.append({"field": field, "html": html})

        # A sentence already says what was matched. A highlight beside it
        # would draw the words of an absent or either/or clause as present.
        if not is_plain(node.get("proposition", {})):
            highlights = []

        out.append({
            "type": "pattern",
            # Significant figures, not decimal places — for the same reason
            # as base_p above. A strong counter-evidence factor can have a
            # lift of 3.4e-06 ("this evidence makes the value essentially
            # impossible"); round(_, 2) turns that into 0.0, which renders
            # as "x 0.0" and zeroes the whole multiplicative chain. The
            # magnitude is the information here, so keep it and let the UI
            # decide how to show a very small one.
            "lift": float(f"{lift:.4g}"),
            "propositions": propositions,
            "highlights": highlights,
            # A prior is shown only beside a lift that clearly moves the
            # value: next to a lift near 1 it reads as evidence that is not
            # there.
            "priors": _linked_priors(node) if max(lift, 1 / lift) >= PRIOR_MIN_LIFT else [],
        })
    # Don't recurse into product/related children -- the top-level
    # tree usually has one product node containing the relevant
    # baseP + relatedPropositionLift children.
    for child in node.get("factors", []):
        if isinstance(child, dict):
            _walk_why_grouped(child, out)


def _collect_props(prop: dict, out: list[dict]) -> None:
    """Flatten a $why proposition into {field, value} pairs.

    Handles both API generations. v1 wraps every value in an operator
    (`{vendor: {$has: "Kesko"}}`) and groups conjunctions under `$and`;
    v2 returns the bare value (`{vendor: "Kesko"}`) and groups under
    `$group`. Both are accepted, so one explanation UI serves both --
    without this, every v2 factor collects nothing and the popup
    silently degrades to the base rate alone.

    A proposition that is not a plain statement (`$not`, `$on`, `$or`, an
    operator not known here) becomes ONE entry whose `text` is the whole
    sentence; see `why_reading`.
    """
    for grouping in ("$and", "$group"):
        if grouping in prop and is_plain(prop):
            for sub in prop[grouping]:
                _collect_props(sub, out)
            return
    if not (is_plain(prop) and _draws_as_chips(prop)):
        scope = lambda field: field == "customer_id" or field.startswith("customer_id.")
        fields = [f for f in fields_of(prop) if not scope(f)]
        sentence = read(prop, skip=scope)
        if sentence:
            out.append({"field": fields[0] if fields else "", "value": "",
                        "text": sentence, "fields": fields})
        return
    for field_name, cond in prop.items():
        if isinstance(cond, dict):
            # $has = exact value, $match = text token, $is / $numeric = the value
            out.extend({"field": field_name, "value": str(value)} for value in cond.values())
        elif cond is not None:
            # v2: the proposition carries the value directly.
            out.append({"field": field_name, "value": str(cond)})


# The operators whose value reads right after "<field> is".
_CHIP_OPERATORS = {"$has", "$match", "$is", "$numeric"}


def _draws_as_chips(prop: dict) -> bool:
    """False for a comparison or a prefix: "amount is 10" would claim something else."""
    return all(set(cond) <= _CHIP_OPERATORS for cond in prop.values() if isinstance(cond, dict))


@dataclass
class InvoicePrediction:
    invoice_id: str
    vendor: str
    amount: float
    approver: str | None
    approver_confidence: float
    gl_code: str | None
    gl_label: str | None
    gl_confidence: float
    source: str
    confidence: float
    invoice_date: str | None = None
    due_days: int | None = None
    vat_pct: str | None = None
    vendor_country: str | None = None
    category: str | None = None
    description: str | None = None
    gl_alternatives: list[dict] = field(default_factory=list)
    approver_alternatives: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "invoice_id": self.invoice_id,
            "vendor": self.vendor,
            "vendor_country": self.vendor_country,
            "category": self.category,
            "description": self.description,
            "amount": self.amount,
            "invoice_date": self.invoice_date,
            "due_days": self.due_days,
            "vat_pct": self.vat_pct,
            "approver": self.approver,
            "approver_confidence": round(self.approver_confidence, 2),
            "gl_code": self.gl_code,
            "gl_label": self.gl_label,
            "gl_confidence": round(self.gl_confidence, 2),
            "source": self.source,
            "confidence": round(self.confidence, 2),
            "gl_alternatives": self.gl_alternatives,
            "approver_alternatives": self.approver_alternatives,
        }


# ── Rules engine ─────────────────────────────────────────────────
#
# Rules are mined per-customer from _relate patterns rather than hard-coded.
# A rule is {name, vendor, gl_code, approver} where historical support is
# >= 0.95 with at least 5 matching invoices. See mine_rules_for_customer()
# in quality_service.py.
#
# The legacy global RULES list is intentionally empty so any caller that
# still uses check_rules(invoice) without a rules argument gets "no rule
# applied" \u2014 which routes through Aito _predict, the safe fallback.
RULES: list[dict] = []


def check_rules(invoice: dict, rules: list[dict] | None = None) -> tuple[str, str, str] | None:
    """Check if any rule matches the invoice.

    Each rule is {name, vendor, gl_code, approver}. Match by vendor equality.
    Returns (gl_code, approver, rule_name) or None.

    If rules is None, falls back to the (empty) global RULES list.
    """
    rule_list = rules if rules is not None else RULES
    vendor = invoice.get("vendor")
    for rule in rule_list:
        if rule.get("vendor") and rule["vendor"] == vendor:
            return rule["gl_code"], rule["approver"], rule["name"]
    return None


def predict_invoice(client: AitoClient, invoice: dict, rules: list[dict] | None = None) -> InvoicePrediction:
    """Predict GL code and approver for a single invoice.

    If rules are provided (typically the per-customer set from
    mine_rules_for_customer), vendor-equality rules short-circuit the
    Aito call and produce source="rule".
    """
    from src.date_window import shift_iso

    invoice_id = invoice["invoice_id"]
    vendor = invoice["vendor"]
    amount = invoice["amount"]
    # invoice_date shifted to a rolling window so the demo never goes stale
    invoice_date = shift_iso(invoice.get("invoice_date"))
    due_days = invoice.get("due_days")
    vat_pct = invoice.get("vat_pct")
    vendor_country = invoice.get("vendor_country")
    category = invoice.get("category")
    description = invoice.get("description")

    rule_match = check_rules(invoice, rules=rules)
    if rule_match:
        gl_code, approver_id, rule_name = rule_match
        # Mined rules store the employee_id, same as the invoices they
        # were mined from, so this path needs the same resolution as the
        # predicted one.
        approver = resolve(
            tenant_employee_names(client, invoice.get("customer_id", "")), approver_id,
        ) or approver_id
        # Mined-rule explanations look like a single pattern card with
        # one proposition (the rule name) and lift 1.0 — same grouped
        # shape as Aito _predict $why factors so the renderer is uniform.
        rule_why = [{
            "type": "pattern",
            "lift": 1.0,
            "propositions": [{"field": "rule", "value": rule_name}],
        }]
        gl_label = GL_LABELS.get(gl_code, gl_code)
        return InvoicePrediction(
            invoice_id=invoice_id,
            vendor=vendor,
            vendor_country=vendor_country,
            category=category,
            description=description,
            amount=amount,
            invoice_date=invoice_date,
            due_days=due_days,
            vat_pct=vat_pct,
            approver=approver,
            approver_confidence=0.99,
            gl_code=gl_code,
            gl_label=gl_label,
            gl_confidence=0.99,
            source="rule",
            confidence=0.99,
            gl_alternatives=[{"value": gl_code, "display": f"{gl_code} \u2013 {gl_label}", "confidence": 0.99, "why": rule_why}],
            approver_alternatives=[{"value": approver_id, "display": approver, "confidence": 0.99, "why": rule_why}],
        )

    where = {"vendor": vendor, "amount": amount}
    if "customer_id" in invoice:
        where["customer_id"] = invoice["customer_id"]
    if "category" in invoice:
        where["category"] = invoice["category"]
    # Description is a Text field in the schema; including it lets
    # Aito's analyzer match on tokens like "Monthly mobile
    # subscription" -> telecom GL, on top of the structured signals.
    if invoice.get("description"):
        where["description"] = invoice["description"]

    try:
        gl_result = client.predict("invoices", where, "gl_code")
        # `approver.customer_id` confines the candidate employees to this
        # tenant. Without it the candidate set is every employee in the
        # instance, exactly as payment matching ranked over every invoice.
        approver_where = dict(where)
        if invoice.get("customer_id"):
            approver_where["approver.customer_id"] = invoice["customer_id"]
        # `approver` is a link, so the hits are employee rows: `basedOn`
        # lets the model generalise over the person's role and department
        # (the fixture escalates invoices over 10k to a senior signer, and
        # that is learnable as ROLE rather than as a list of names), and
        # selecting `name` means the person comes back with the prediction
        # instead of needing a second lookup.
        approver_result = client.predict(
            "invoices", approver_where, "approver",
            based_on=["role", "department"],
            extra_select=["name", "role", "department"],
        )
    except AitoError:
        return InvoicePrediction(
            invoice_id=invoice_id,
            vendor=vendor,
            vendor_country=vendor_country,
            category=category,
            description=description,
            amount=amount,
            invoice_date=invoice_date,
            due_days=due_days,
            vat_pct=vat_pct,
            approver=None,
            approver_confidence=0.0,
            gl_code=None,
            gl_label=None,
            gl_confidence=0.0,
            source="review",
            confidence=0.0,
        )

    gl_hits = gl_result.get("hits", [])
    approver_hits = approver_result.get("hits", [])

    gl_top = gl_hits[0] if gl_hits else None
    approver_top = approver_hits[0] if approver_hits else None

    gl_code = gl_top["feature"] if gl_top else None
    gl_conf = gl_top["$p"] if gl_top else 0.0
    # The model predicts an employee_id; the page shows a person. `name`
    # rides along on the hit because approver links to employees, so the
    # roster is only needed for hits that somehow lack it.
    employee_names = _names_from_hits(approver_hits) or tenant_employee_names(
        client, invoice.get("customer_id", "")
    )
    approver_name = resolve(employee_names, approver_top["feature"] if approver_top else None)
    approver_conf = approver_top["$p"] if approver_top else 0.0

    overall_conf = min(gl_conf, approver_conf)
    source = "review" if overall_conf < REVIEW_THRESHOLD else "aito"

    return InvoicePrediction(
        invoice_id=invoice_id,
        vendor=vendor,
        vendor_country=vendor_country,
        category=category,
        description=description,
        amount=amount,
        invoice_date=invoice_date,
        due_days=due_days,
        vat_pct=vat_pct,
        approver=approver_name,
        approver_confidence=approver_conf,
        gl_code=gl_code,
        gl_label=GL_LABELS.get(gl_code, gl_code) if gl_code else None,
        gl_confidence=gl_conf,
        source=source,
        confidence=overall_conf,
        gl_alternatives=_extract_alternatives(gl_hits, GL_LABELS),
        approver_alternatives=_extract_alternatives(
            approver_hits, employee_names, label_replaces_value=True,
        ),
    )


def predict_batch(
    client: AitoClient,
    invoices: list[dict],
    customer_id: str | None = None,
    rules: list[dict] | None = None,
) -> list[InvoicePrediction]:
    """Predict GL code and approver for a batch of invoices.

    `rules` is the per-customer mined rules set; pass-through to
    predict_invoice so high-precision patterns short-circuit Aito calls.
    """
    if customer_id:
        invoices = [{**inv, "customer_id": customer_id} for inv in invoices]
    return [predict_invoice(client, inv, rules=rules) for inv in invoices]


def compute_metrics(predictions: list[InvoicePrediction]) -> dict:
    """Compute dashboard metrics from a set of predictions."""
    total = len(predictions)
    if total == 0:
        return {"automation_rate": 0, "avg_confidence": 0, "rule_count": 0, "aito_count": 0, "review_count": 0}

    rule_count = sum(1 for p in predictions if p.source == "rule")
    aito_count = sum(1 for p in predictions if p.source == "aito")
    review_count = sum(1 for p in predictions if p.source == "review")
    automated = rule_count + aito_count

    confidences = [p.confidence for p in predictions if p.confidence > 0]
    avg_confidence = sum(confidences) / len(confidences) if confidences else 0

    return {
        "automation_rate": round(automated / total, 2),
        "avg_confidence": round(avg_confidence, 2),
        "total": total,
        "rule_count": rule_count,
        "aito_count": aito_count,
        "review_count": review_count,
    }


