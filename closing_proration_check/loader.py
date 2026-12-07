import json
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Optional, Sequence

from .model import (KINDS, MAX_ADJUSTMENTS, MAX_ITEMS, MAX_TEXT, SECTIONS, Adjustment, InputError, Item, Loan,
                    Prepaid, Sheet)
from .rules import d360

DIGITS = "0123456789"
PRINTABLE = "".join(chr(c) for c in range(32, 127))


def reject(name: str) -> None:
    raise ValueError("not allowed")


def parse_text(text: str) -> Dict[str, object]:
    try:
        data = json.loads(text, parse_float=reject, parse_constant=reject)
    except (ValueError, RecursionError):
        raise InputError("not valid JSON")
    if not isinstance(data, dict):
        raise InputError("the top level must be a JSON object")
    return data


def obj(value: object, where: str, allowed: Sequence[str], required: Sequence[str]) -> Dict[str, object]:
    if not isinstance(value, dict):
        raise InputError("%s must be an object" % where)
    for key in value:
        if key not in allowed:
            raise InputError("%s has an unknown field: %s" % (where, key[:40]))
    for key in required:
        if key not in value:
            raise InputError("%s is missing %s" % (where, key))
    return value


def money(value: object, where: str, places: int = 6, negative: bool = True) -> Decimal:
    """A decimal string such as 53.68 or -107.36 with at most `places` digits after the point."""
    text = value if isinstance(value, str) else ""
    body = text[1:] if text.startswith("-") and negative else text
    whole, dot, fraction = body.partition(".")
    ok = (0 < len(whole) <= 12 and all(c in DIGITS for c in whole) and len(fraction) <= places
          and all(c in DIGITS for c in fraction) and (dot == "" or len(fraction) > 0))
    if not ok:
        raise InputError("%s must be a decimal string with at most %d decimals" % (where, places))
    try:
        return Decimal(text)
    except InvalidOperation:
        raise InputError("%s must be a decimal string" % where)


def day(value: object, where: str) -> date:
    text = value if isinstance(value, str) else ""
    ok = (len(text) == 10 and text[4] == "-" and text[7] == "-"
          and all(c in DIGITS for c in text[:4] + text[5:7] + text[8:]))
    if ok:
        try:
            result = date(int(text[:4]), int(text[5:7]), int(text[8:]))
            if 1900 <= result.year <= 2200:
                return result
        except ValueError:
            ok = False
    raise InputError("%s must be a real date written YYYY-MM-DD (years 1900 to 2200)" % where)


def choice(value: object, where: str, options: Sequence[str]) -> str:
    if not isinstance(value, str) or value not in options:
        raise InputError("%s must be one of: %s" % (where, ", ".join(options)))
    return value


def text(value: object, where: str, empty: bool = False) -> str:
    if (not isinstance(value, str) or len(value) > MAX_TEXT or any(c not in PRINTABLE for c in value)
            or (not empty and value.strip() == "")):
        raise InputError("%s must be printable ASCII text of at most %d characters%s" % (where, MAX_TEXT, "" if empty else ", not blank"))
    return value


def count(value: object, where: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or abs(value) > 100000:
        raise InputError("%s must be a whole number" % where)
    return value


def parse_loan(value: object) -> Loan:
    keys = ("principal", "annual_rate", "first_payment_date", "day_count", "per_diem_rounding", "total_from")
    data = obj(value, "loan", keys, keys)
    principal = money(data["principal"], "loan.principal", 2, False)
    rate = money(data["annual_rate"], "loan.annual_rate", 6, False)
    first = day(data["first_payment_date"], "loan.first_payment_date")
    if first.day != 1:
        raise InputError("loan.first_payment_date must be the 1st of a month")
    if principal <= 0 or rate > 100:
        raise InputError("loan.principal must be above 0 and loan.annual_rate at most 100")
    return Loan(principal, rate, first, choice(data["day_count"], "loan.day_count", ("365", "360", "actual")),
                choice(data["per_diem_rounding"], "loan.per_diem_rounding", ("half_up", "truncate")),
                choice(data["total_from"], "loan.total_from", ("disclosed_per_diem", "exact")))


def parse_item(value: object, number: int) -> Item:
    where = "items[%d]" % number
    keys = ("name", "kind", "amount", "period_start", "period_end", "paid_by_seller", "basis")
    data = obj(value, where, keys, keys)
    paid = data["paid_by_seller"]
    if not isinstance(paid, bool):
        raise InputError("%s.paid_by_seller must be true or false" % where)
    start = day(data["period_start"], where + ".period_start")
    end = day(data["period_end"], where + ".period_end")
    if end < start:
        raise InputError("%s.period_end is before period_start" % where)
    basis = choice(data["basis"], where + ".basis", ("actual", "30_360"))
    if basis == "30_360" and d360(start, end + timedelta(days=1)) <= 0:
        raise InputError("%s has a zero-length period under 30_360" % where)
    return Item(text(data["name"], where + ".name"), choice(data["kind"], where + ".kind", KINDS),
                money(data["amount"], where + ".amount", 2, False), start, end, paid, basis)


def parse_prepaid(value: object) -> Prepaid:
    keys = ("per_diem", "days", "rate", "amount")
    data = obj(value, "disclosed.prepaid_interest", keys, keys)
    amount = None if data["amount"] is None else money(data["amount"], "disclosed.prepaid_interest.amount", 6)
    return Prepaid(money(data["per_diem"], "disclosed.prepaid_interest.per_diem", 6, False),
                   count(data["days"], "disclosed.prepaid_interest.days"),
                   money(data["rate"], "disclosed.prepaid_interest.rate", 6, False), amount)


def parse_adjustment(value: object, number: int) -> Adjustment:
    where = "adjustments[%d]" % number
    keys = ("name", "amount", "section", "period_text")
    data = obj(value, where, keys, keys)
    return Adjustment(text(data["name"], where + ".name"), money(data["amount"], where + ".amount", 6),
                      choice(data["section"], where + ".section", SECTIONS),
                      text(data["period_text"], where + ".period_text", True))


def unique(names: List[str], where: str) -> None:
    if len(set(names)) != len(names):
        raise InputError("%s has a repeated name" % where)


def parse_document(raw: str) -> Sheet:
    data = obj(parse_text(raw), "the file", ("closing_date", "disbursement_date", "closing_day_owner", "loan", "items", "disclosed"),
               ("closing_date", "closing_day_owner", "loan", "items", "disclosed"))
    closing = day(data["closing_date"], "closing_date")
    disbursement: Optional[date] = day(data["disbursement_date"], "disbursement_date") if "disbursement_date" in data else None
    owner = choice(data["closing_day_owner"], "closing_day_owner", ("buyer", "seller"))
    raw_items = data["items"]
    if not isinstance(raw_items, list) or len(raw_items) > MAX_ITEMS:
        raise InputError("items must be a list of at most %d objects" % MAX_ITEMS)
    items = [parse_item(v, i) for i, v in enumerate(raw_items)]
    unique([i.name for i in items], "items")
    disclosed = obj(data["disclosed"], "disclosed", ("prepaid_interest", "adjustments"), ("prepaid_interest", "adjustments"))
    raw_adj = disclosed["adjustments"]
    if not isinstance(raw_adj, list) or len(raw_adj) > MAX_ADJUSTMENTS:
        raise InputError("disclosed.adjustments must be a list of at most %d objects" % MAX_ADJUSTMENTS)
    adjustments = [parse_adjustment(v, i) for i, v in enumerate(raw_adj)]
    unique([a.name for a in adjustments], "disclosed.adjustments")
    return Sheet(closing, disbursement, owner, parse_loan(data["loan"]), items,
                 parse_prepaid(disclosed["prepaid_interest"]), adjustments)
