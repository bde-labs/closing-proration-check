import calendar
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import List, Optional, Tuple

from .model import TAX_KINDS, Adjustment, Finding, Item, Sheet

CENT = Decimal("0.01")
RULE_PER_DIEM = "1026.37(o)(4)(i)(A) cmt 37(o)(4)(i)(A)-1"
RULE_PREPAID = "1026.38(g)(2)"
RULE_SECTION = "1026.38(j)(1) and (j)(2)"
RULE_PERIOD = "1026.38(j)(1)(vii)-(ix) and (j)(2)(viii)-(x)"
CONVENTION = "convention"


def fmt(value: Decimal) -> str:
    return format(value, "f")


def cents(value: Decimal, mode: str) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP if mode == "half_up" else ROUND_DOWN)


def cents_fraction(value: Fraction, mode: str) -> Decimal:
    scaled = value * 100
    sign = -1 if scaled < 0 else 1
    mag = abs(scaled)
    whole = round_div(mag.numerator, mag.denominator) if mode == "half_up" else mag.numerator // mag.denominator
    return (Decimal(sign * whole) / 100).quantize(CENT)


def year_denominator(day_count: str, closing: date) -> int:
    if day_count == "actual":
        return 366 if calendar.isleap(closing.year) else 365
    return int(day_count)


def label(day_count: str, denominator: int) -> str:
    return day_count if day_count != "actual" else "actual=%d" % denominator


def month_before(first_payment: date) -> date:
    year, month = (first_payment.year - 1, 12) if first_payment.month == 1 else (first_payment.year, first_payment.month - 1)
    return date(year, month, 1)


def d360(start: date, end: date) -> int:
    """30/360 day count (US style, without the end-of-February rule)."""
    first = min(start.day, 30)
    last = 30 if end.day == 31 and first == 30 else end.day
    return 360 * (end.year - start.year) + 30 * (end.month - start.month) + (last - first)


def round_div(top: int, bottom: int) -> int:
    """top / bottom rounded half up, for whole numbers with top >= 0."""
    return (2 * top + bottom) // (2 * bottom)


def clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def split(item: Item, owner: str, basis: str, closing: date) -> Tuple[int, int]:
    """Seller days and total days of the item's period; the seller owns the days before the boundary."""
    boundary = closing if owner == "buyer" else closing + timedelta(days=1)
    if basis == "actual":
        total = (item.period_end - item.period_start).days + 1
        return clamp((boundary - item.period_start).days, 0, total), total
    total = d360(item.period_start, item.period_end + timedelta(days=1))
    return clamp(d360(item.period_start, boundary), 0, total), total


def share(item: Item, days: int, total: int, denominator: Optional[int] = None) -> Decimal:
    whole = int(item.amount * 100)
    return (Decimal(round_div(whole * days, denominator or total)) / 100).quantize(CENT)


def expected(item: Item, owner: str, basis: str, closing: date, denominator: Optional[int] = None) -> Tuple[Decimal, int, int]:
    """The amount the sheet should show (the buyer's share if the seller paid, else the seller's), seller days, total days."""
    seller, total = split(item, owner, basis, closing)
    days = total - seller if item.paid_by_seller else seller
    return share(item, days, total, denominator), seller, total


def check_per_diem(sheet: Sheet) -> List[Finding]:
    loan, shown = sheet.loan, sheet.prepaid.per_diem
    denominator = year_denominator(loan.day_count, sheet.closing_date)
    exact = Fraction(loan.principal) * Fraction(loan.annual_rate) / (100 * denominator)
    wanted = cents_fraction(exact, loan.per_diem_rounding)
    tag = "%s, /%s" % (loan.per_diem_rounding, label(loan.day_count, denominator))
    info = Finding("per-diem", "info", "recomputed per diem %s (%s)" % (fmt(wanted), tag), RULE_PER_DIEM)
    if shown != cents(shown, "half_up"):
        return [info, Finding("per-diem", "error", "disclosed per diem %s has partial cents; show rounded or truncated cents" % fmt(shown), RULE_PER_DIEM)]
    half, cut = cents_fraction(exact, "half_up"), cents_fraction(exact, "truncate")
    if shown == wanted:
        return [info]
    if shown in (half, cut):
        other = "truncated" if shown == cut else "half-up"
        return [info, Finding("per-diem", "warning", "disclosed per diem %s is the %s value, the sheet declares %s" % (fmt(shown), other, loan.per_diem_rounding), CONVENTION)]
    for other in ("365", "360", "actual"):
        other_denominator = year_denominator(other, sheet.closing_date)
        if other_denominator == denominator:
            continue
        value = Fraction(loan.principal) * Fraction(loan.annual_rate) / (100 * other_denominator)
        if shown in (cents_fraction(value, "half_up"), cents_fraction(value, "truncate")):
            text = "disclosed per diem %s matches /%d, sheet declares %s" % (fmt(shown), other_denominator, label(loan.day_count, denominator))
            return [info, Finding("per-diem", "error", text, RULE_PER_DIEM)]
    text = "disclosed per diem %s matches neither the half-up value %s nor the truncated value %s (%s)" % (fmt(shown), fmt(half), fmt(cut), tag)
    return [info, Finding("per-diem", "error", text, RULE_PER_DIEM)]


def check_prepaid(sheet: Sheet) -> List[Finding]:
    loan, shown = sheet.loan, sheet.prepaid
    start = sheet.disbursement_date or sheet.closing_date
    end = month_before(loan.first_payment_date)
    days = (end - start).days
    denominator = year_denominator(loan.day_count, sheet.closing_date)
    exact_total = Fraction(loan.principal) * Fraction(loan.annual_rate) * days / (100 * denominator)
    from_disclosed = cents(shown.per_diem * days, "half_up")
    from_exact = cents_fraction(exact_total, "half_up")
    total = from_disclosed if loan.total_from == "disclosed_per_diem" else from_exact
    out = [Finding("prepaid-days", "info", "%d day(s) from %s to %s, total %s (total_from %s)" % (days, start.isoformat(), end.isoformat(), fmt(total), loan.total_from), RULE_PREPAID)]
    if shown.days != days:
        gap = shown.days - days
        text = "sheet shows %d days, recomputed %d" % (shown.days, days)
        if abs(gap) == 1:
            text += " (off by one: the sheet is one day too %s)" % ("many" if gap > 0 else "few")
        out.append(Finding("prepaid-days", "error", text, RULE_PREPAID))
    amount = shown.amount
    if amount is None:
        text = "amount is blank; 0 days must show 0.00" if days == 0 else "amount is blank, recomputed %s" % fmt(total)
        out.append(Finding("prepaid-days", "error", text, "1026.38(g)(2) cmt 38(g)(2)-3" if days == 0 else RULE_PREPAID))
    elif amount != total:
        rule, text = RULE_PREPAID, "sheet shows %s, recomputed %s" % (fmt(amount), fmt(total))
        if days == 0:
            rule, text = "1026.38(g)(2) cmt 38(g)(2)-3", "0 days must show 0.00, the sheet shows %s" % fmt(amount)
        elif total < 0 and amount == 0:
            rule, text = "1026.38(g)(2) cmt 38(g)(2)-2", "a negative amount is shown as zero: recomputed %s" % fmt(total)
        elif total < 0 and amount == -total:
            rule, text = "1026.38(g)(2) cmt 38(g)(2)-2", "a negative amount is shown as positive: recomputed %s, the sheet shows %s" % (fmt(total), fmt(amount))
        else:
            other = from_exact if loan.total_from == "disclosed_per_diem" else from_disclosed
            if amount == other:
                text += " (that is the total under total_from %s, the sheet declares %s)" % ("exact" if loan.total_from == "disclosed_per_diem" else "disclosed_per_diem", loan.total_from)
        out.append(Finding("prepaid-days", "error", text, rule))
    if shown.rate != loan.annual_rate:
        out.append(Finding("prepaid-days", "error", "disclosed rate %s differs from annual_rate %s" % (fmt(shown.rate), fmt(loan.annual_rate)), "1026.38(g)(2) cmt 38(g)(2)-4"))
    return out


def hint(item: Item, sheet: Sheet, shown: Decimal) -> str:
    owner, closing = sheet.closing_day_owner, sheet.closing_date
    value, seller, total = expected(item, owner, item.basis, closing)
    if item.basis == "actual" and total == 366 and expected(item, owner, item.basis, closing, 365)[0] == shown:
        return "matches a 365-day denominator on a 366-day period"
    other = "seller" if owner == "buyer" else "buyer"
    if expected(item, other, item.basis, closing)[0] == shown:
        return "matches the closing day given to the %s, the sheet declares closing_day_owner %s" % (other, owner)
    basis = "30_360" if item.basis == "actual" else "actual"
    _, alt_total = split(item, owner, basis, closing)
    if alt_total > 0 and expected(item, owner, basis, closing)[0] == shown:
        return "matches basis %s, the item declares %s" % (basis, item.basis)
    return ""


def check_prorations(sheet: Sheet) -> List[Finding]:
    out: List[Finding] = []
    by_name = {a.name: a for a in sheet.adjustments}
    for item in sheet.items:
        seller, total = split(item, sheet.closing_day_owner, item.basis, sheet.closing_date)
        if total <= 0:
            out.append(Finding("proration-share", "error", "%s: period has 0 days under %s, so it cannot be prorated" % (item.name, item.basis), CONVENTION))
            continue
        days = total - seller if item.paid_by_seller else seller
        value = share(item, days, total)
        who = "buyer" if item.paid_by_seller else "seller"
        out.append(Finding("proration-share", "info", "%s: %d seller days and %d buyer days of %d (%s), %s share %s" % (item.name, seller, total - seller, total, item.basis, who, fmt(value)), CONVENTION))
        found: Optional[Adjustment] = by_name.get(item.name)
        if found is None:
            if value != 0:
                out.append(Finding("proration-share", "error", "%s: no adjustment is disclosed, recomputed %s" % (item.name, fmt(value)), CONVENTION))
        elif found.amount != value:
            text = "%s: disclosed %s, recomputed %s" % (item.name, fmt(found.amount), fmt(value))
            clue = hint(item, sheet, found.amount)
            out.append(Finding("proration-share", "error", text + ("; " + clue if clue else ""), CONVENTION))
    names = [i.name for i in sheet.items]
    for adj in sheet.adjustments:
        if adj.name not in names:
            out.append(Finding("proration-share", "error", "%s: adjustment matches no item, so it cannot be recomputed" % adj.name, CONVENTION))
    return out


def check_direction(sheet: Sheet) -> List[Finding]:
    out: List[Finding] = []
    by_name = {i.name: i for i in sheet.items}
    for adj in sheet.adjustments:
        item = by_name.get(adj.name)
        if item is not None:
            want = "paid_by_seller_in_advance" if item.paid_by_seller else "unpaid_by_seller"
            if adj.section != want:
                out.append(Finding("direction", "error", "%s: shown under %s, but the item is %s so it belongs under %s" % (adj.name, adj.section, "paid by the seller in advance" if item.paid_by_seller else "unpaid by the seller", want), RULE_SECTION))
        if adj.amount < 0:
            out.append(Finding("direction", "error", "%s: amount %s is negative in %s" % (adj.name, fmt(adj.amount), adj.section), RULE_SECTION))
        if item is not None and item.kind in TAX_KINDS and adj.period_text.strip() == "":
            out.append(Finding("direction", "error", "%s: a %s adjustment must state the time period corresponding to the amount" % (adj.name, item.kind), RULE_PERIOD))
    return out


def check_sheet(sheet: Sheet) -> List[Finding]:
    return check_per_diem(sheet) + check_prepaid(sheet) + check_prorations(sheet) + check_direction(sheet)
