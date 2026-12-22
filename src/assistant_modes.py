"""What an assistant would do with a line on the CFO view, by the demo's existing thresholds.

Act on its own, propose to a person, always hand to a person, or stay
quiet (ADR 0033, the optional sixth panel). Nothing here is a new
threshold: each mode is a bar the demo already applies on another page,
and says which, so the panel shows what those bars would mean if an
assistant worked through this month's lines. Changing a bar is a product
decision, not this module's.
"""

from src.formfill_service import PREDICT_FIELDS
from src.invoice_service import REVIEW_THRESHOLD

# Form Fill fills the GL account without asking at this probability.
GL_AUTOFILL = next(f["auto_prefill_threshold"] for f in PREDICT_FIELDS if f["field"] == "gl_code")
MODES = ("act", "propose", "person", "quiet")


def assistant_mode(item: dict, duplicate: bool = False) -> dict | None:
    """The mode for one checked line, with the existing bar it rests on.

    `item` is a line as src/cfo_lines.py returns it: {line, flag, overridden}.
    None when there is nothing to do: the line fits the pattern.
    """
    if item["overridden"]:
        return {"mode": "quiet", "because": "a person has already corrected this line"}
    if duplicate:
        return {"mode": "person", "because": "a likely duplicate: paying twice is money out"}
    flag = item["flag"]
    if flag is None:
        return None
    if flag.get("category") != "gl_mismatch":
        return {"mode": "person",
                "because": "the flag is about the vendor, amount or approver, not the account"}
    p = flag.get("why_p") or 0.0
    if p >= GL_AUTOFILL:
        return {"mode": "act",
                "because": f"Aito expects {flag.get('why_value')} at {p:.0%}: at or above the "
                           f"{GL_AUTOFILL:.0%} at which Form Fill fills the account without asking"}
    if p >= REVIEW_THRESHOLD:
        return {"mode": "propose",
                "because": f"Aito expects {flag.get('why_value')} at {p:.0%}: below Form Fill's "
                           f"{GL_AUTOFILL:.0%}, so a person confirms"}
    return {"mode": "quiet",
            "because": f"{p:.0%} is under the {REVIEW_THRESHOLD:.0%} below which Invoice "
                       "Processing sends a prediction to review: too thin to raise"}


def assistant_summary(items: list[dict], duplicate_ids: set[str]) -> dict:
    """Lines and euros per mode."""
    summary = {mode: {"lines": 0, "euros": 0.0} for mode in MODES}
    for item in items:
        mode = assistant_mode(item, item["line"]["invoice_id"] in duplicate_ids)
        if mode is None:
            continue
        summary[mode["mode"]]["lines"] += 1
        summary[mode["mode"]]["euros"] = round(summary[mode["mode"]]["euros"] + float(item["line"]["amount"]), 2)
    return summary
