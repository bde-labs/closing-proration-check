from datetime import date
from decimal import Decimal
from typing import List, NamedTuple, Optional

MAX_FILE_BYTES = 65536
MAX_ITEMS = 50
MAX_ADJUSTMENTS = 50
MAX_TEXT = 120
KINDS = ("city_tax", "county_tax", "assessment", "hoa", "other")
TAX_KINDS = ("city_tax", "county_tax", "assessment")
SECTIONS = ("paid_by_seller_in_advance", "unpaid_by_seller")


class InputError(Exception):
    """The input cannot be used: the run exits 2 with one stderr line."""


class Finding(NamedTuple):
    check: str
    severity: str
    message: str
    rule: str


class Loan(NamedTuple):
    principal: Decimal
    annual_rate: Decimal
    first_payment_date: date
    day_count: str
    per_diem_rounding: str
    total_from: str


class Item(NamedTuple):
    name: str
    kind: str
    amount: Decimal
    period_start: date
    period_end: date
    paid_by_seller: bool
    basis: str


class Prepaid(NamedTuple):
    per_diem: Decimal
    days: int
    rate: Decimal
    amount: Optional[Decimal]


class Adjustment(NamedTuple):
    name: str
    amount: Decimal
    section: str
    period_text: str


class Sheet(NamedTuple):
    closing_date: date
    disbursement_date: Optional[date]
    closing_day_owner: str
    loan: Loan
    items: List[Item]
    prepaid: Prepaid
    adjustments: List[Adjustment]
