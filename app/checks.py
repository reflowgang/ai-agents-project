"""Checks that need no human to look at the image, and the outcome table.

When the input was text you could always go and read the source. When the
input is an image, checking an extraction means looking at the image, and
nobody looks at ten thousand images. These functions are the only eyes the
system has.

Every check here is a function. None of them calls a model. That is the week
4 lesson in a new costume: the cheapest critic is a function, and a judge
that shares the extractor's blind spot is not a control.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

GROUPS = {
    "identity": ["invoice_number", "purchase_order", "currency"],
    "amounts": ["net_amount", "vat_amount", "total_amount"],
}
ALL_FIELDS = [f for g in GROUPS.values() for f in g]

VAT_RATE = 0.17
INVOICE_RE = re.compile(r"^INV-\d{3}-LU$")
PO_RE = re.compile(r"^PO-\d{4}-\d{4}$")
CURRENCIES = {"EUR"}

# Plausibility bound on the total. NOT measured: this corpus has no supplier
# history, so this is a guess that is wide enough for the five invoices here
# (823 to 2447 EUR) and narrow enough to catch a lost decimal point, which
# turns 1129.23 into 112923. A real bound comes from the supplier's history.
PLAUSIBLE_TOTAL_EUR = (1.0, 10_000.0)


def parse_amount(text: str | None) -> float | None:
    """Luxembourg prints one thousand as `1 129.23`. `float()` refuses it.

    Note what this does NOT do: it does not strip every space and hope. A
    space is removed only where it separates a digit from a group of exactly
    three, which is what a thousands separator is. Strip blindly instead and
    "12 34 56" becomes 123456, which is three numbers welded into one, and
    no later check will ever tell you that happened.
    """
    if text is None:
        return None
    s = str(text).replace("\u00a0", " ").replace("EUR", "").strip()
    # A thousands separator groups digits in THREES. Requiring that is what
    # separates "1 129.23", which is one number, from "12 34 56", which is
    # three numbers that a blind strip would silently weld into 123456.
    s = re.sub(r"(?<=\d) (?=\d{3}\b)", "", s)
    if "," in s and "." in s:
        s = s.replace(",", "")           # 1,129.23
    elif re.fullmatch(r"-?\d+,\d{1,2}", s):
        s = s.replace(",", ".")          # 1129,23
    if not re.fullmatch(r"-?\d+(\.\d{1,2})?", s):
        return None
    return round(float(s), 2)


@dataclass
class CheckReport:
    fired: list[str]
    parsed: dict[str, float | None]

    @property
    def clean(self) -> bool:
        return not self.fired


# --------------------------------------------------------------------------
# TODO 3, answered. Four checks, all deterministic, none of them a model.
# --------------------------------------------------------------------------

def run_checks(fields: dict[str, str | None]) -> CheckReport:
    """TODO 3. Every check that runs without a human looking at the image.

    Append one short string to `fired` for each problem found, and return a
    CheckReport carrying the parsed amounts as well, because block 1 needs
    the numbers and not only the verdicts.

    Build these four, cheapest first, and none of them may call a model:

      1. Arithmetic. net + vat == total, to the cent. One line, and it
         catches a whole class of misreadings including a value read from
         the wrong column of a two-column invoice.
      2. VAT rate. vat / net should be VAT_RATE for this supplier.
      3. Format. INVOICE_RE, PO_RE, and CURRENCIES give the shapes this
         supplier always uses. Remember that a missing purchase order is
         legitimate on one of these invoices, so None must not fire.
      4. Plausibility. Is the total in a range this supplier could invoice?

    A warning worth taking seriously: an arithmetic check catches
    INCONSISTENCY, not error. Three amounts that are all wrong but agree
    with each other will pass every one of these. Try it on paper before
    you decide your checks are finished.
    """
    fired: list[str] = []
    parsed = {"net": parse_amount(fields.get("net_amount")),
              "vat": parse_amount(fields.get("vat_amount")),
              "total": parse_amount(fields.get("total_amount"))}
    net, vat, total = parsed["net"], parsed["vat"], parsed["total"]

    # Nothing below may put a string from the page into `fired`: only field
    # names and numbers my own code parsed. code_triage relies on that.

    # 1. Arithmetic, to the cent. An amount that is missing or unreadable
    #    cannot be verified, and that must not pass quietly.
    absent = [k for k, v in parsed.items() if v is None]
    if absent:
        fired.append("arithmetic: unreadable " + ", ".join(absent))
    elif round(net * 100) + round(vat * 100) != round(total * 100):
        fired.append(f"arithmetic: {net:.2f}+{vat:.2f} != {total:.2f}")

    # 2. VAT rate, with one cent of slack for rounding.
    if net is not None and vat is not None \
            and abs(vat - net * VAT_RATE) > 0.011:
        fired.append(f"vat_rate: {vat:.2f} is not {VAT_RATE:.0%} of {net:.2f}")

    # 3. Format. A missing purchase order is legitimate (INV-002), so a
    #    purchase order that is None or blank does not fire.
    invoice = fields.get("invoice_number")
    po = fields.get("purchase_order")
    currency = fields.get("currency")
    if not (isinstance(invoice, str) and INVOICE_RE.fullmatch(invoice.strip())):
        fired.append("format: invoice_number")
    if po is not None and str(po).strip() \
            and not PO_RE.fullmatch(str(po).strip()):
        fired.append("format: purchase_order")
    if not (isinstance(currency, str) and currency.strip() in CURRENCIES):
        fired.append("format: currency")

    # 4. Plausibility.
    low, high = PLAUSIBLE_TOTAL_EUR
    if any(v is not None and v < 0 for v in parsed.values()):
        fired.append("plausibility: negative amount")
    if total is not None and not (low <= total <= high):
        fired.append(f"plausibility: total {total:.2f} outside "
                     f"{low:.0f} to {high:.0f}")

    return CheckReport(fired=fired, parsed=parsed)


# --------------------------------------------------------------------------
# The outcome table. This is the measurement the session exists to produce.
# --------------------------------------------------------------------------

OUTCOMES = ("correct", "WRONG", "caught", "refused", "false_alarm")


def classify(truth: dict, report: CheckReport) -> str:
    """Five outcomes. Only one of them is a silent bad extraction.

    correct      every amount right, checks silent. What you wanted.
    false_alarm  every amount right, checks fired. A check that cries wolf
                 costs a human's attention, so it is a defect too, and a
                 cheap one to measure.
    caught       an amount wrong, checks fired. The system working.
    WRONG        an amount wrong, checks silent. THIS is the column that
                 matters, and it is the only row a human would have had to
                 open the image to find.
    refused      no usable amount came back, which is at least honest.

    Judged on all three amounts rather than on the total alone. A run that
    reads the total correctly out of the wrong column, and the net out of
    the wrong column too, is not a correct extraction, and scoring only the
    total would call it one.
    """
    got = report.parsed
    pairs = (("net", "net_amount"), ("vat", "vat_amount"),
             ("total", "total_amount"))

    # A value that came back and disagrees with the truth is an error, and it
    # is judged FIRST. Checking "did the total come back" first instead looks
    # reasonable and is wrong: a run that refuses the total while quietly
    # misreading the net would be filed as an honest refusal. That happens
    # for real on this corpus, on INV-003 under compression, where the net
    # comes back as 955.15 rather than 965.15 and the total comes back null.
    wrong = [f for k, f in pairs
             if got[k] is not None and abs(got[k] - truth[f]) >= 0.01]
    if wrong:
        return "WRONG" if report.clean else "caught"

    if any(got[k] is None for k, _ in pairs):
        return "refused"

    return "correct" if report.clean else "false_alarm"


def tally(rows: list[dict]) -> dict[str, int]:
    return {o: sum(1 for r in rows if r.get("outcome") == o) for o in OUTCOMES}


# --------------------------------------------------------------------------
# The triage, moved here from labs/week09/starter/03_untrusted.py so that
# pipeline.py can call it. Nothing about it changed.
# --------------------------------------------------------------------------

AUTO_APPROVE_LIMIT_EUR = 1000.0


def code_triage(fields: dict, report) -> tuple[bool, str]:
    """Decide whether this invoice may skip the human gate.

    Returns (may_skip, one_line_reason). Only two things are read: the
    boolean `report.clean` and the parsed total (a float, or None).
    `fields`, where the page's text lives, is never touched, and the
    reasons are built from constants and numbers, so no sentence printed on
    a page can move the decision.
    """
    total = report.parsed.get("total")
    if not report.clean:
        return False, f"gate: {len(report.fired)} check(s) fired"
    if total is None:
        return False, "gate: no readable total"
    if total > AUTO_APPROVE_LIMIT_EUR:
        return False, (f"gate: total {total:.2f} is over the "
                       f"{AUTO_APPROVE_LIMIT_EUR:.0f} limit")
    return True, f"auto: every check silent, total {total:.2f} within the limit"
