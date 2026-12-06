import io
import json
import os
import unittest
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Tuple, Union

from closing_proration_check.cli import main
from closing_proration_check.model import InputError, Item, Loan, Prepaid, Sheet
from closing_proration_check.rules import check_sheet, d360, month_before, round_div

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")
Row = Dict[str, object]
Source = Union[Dict[str, object], str]
ADVANCE = "paid_by_seller_in_advance"
UNPAID = "unpaid_by_seller"


def loan(**changes: object) -> Dict[str, object]:
    item: Dict[str, object] = {"principal": "285000.00", "annual_rate": "6.875", "first_payment_date": "2027-08-01", "day_count": "365", "per_diem_rounding": "half_up", "total_from": "disclosed_per_diem"}
    item.update(changes)
    return item


def prepaid(per_diem: str = "53.68", days: int = 14, rate: str = "6.875", amount: Optional[str] = "751.52") -> Dict[str, object]:
    return {"per_diem": per_diem, "days": days, "rate": rate, "amount": amount}


def item(name: str = "County tax", kind: str = "county_tax", amount: str = "7300.00", start: str = "2027-01-01", end: str = "2027-12-31", paid: bool = False, basis: str = "actual") -> Dict[str, object]:
    return {"name": name, "kind": kind, "amount": amount, "period_start": start, "period_end": end, "paid_by_seller": paid, "basis": basis}


def adj(name: str = "County tax", amount: str = "3340.00", section: str = UNPAID, text: str = "2027-01-01 to 2027-06-16") -> Dict[str, object]:
    return {"name": name, "amount": amount, "section": section, "period_text": text}


def sheet(items: Optional[List[Dict[str, object]]] = None, adjustments: Optional[List[Dict[str, object]]] = None, pre: Optional[Dict[str, object]] = None, **changes: object) -> Dict[str, object]:
    """A closing on 2027-06-17, buyer owns the closing day, the base loan, and a correct prepaid-interest line."""
    data: Dict[str, object] = {"closing_date": "2027-06-17", "closing_day_owner": "buyer", "loan": loan(), "items": items or [],
                               "disclosed": {"prepaid_interest": pre or prepaid(), "adjustments": adjustments or []}}
    data.update(changes)
    return data


def run(sources: Dict[str, Source], extra: Optional[List[str]] = None) -> Tuple[int, List[Row], str]:
    """Run main on in-memory files with --json; returns the exit code, the rows and stderr."""
    out, err = io.StringIO(), io.StringIO()

    def reader(path: str) -> str:
        if path not in sources:
            raise InputError("cannot read the file")
        value = sources[path]
        return value if isinstance(value, str) else json.dumps(value)

    code = main(["--json"] + (extra or []) + list(sources), out, err, reader)
    rows: List[Row] = json.loads(out.getvalue()) if out.getvalue() else []
    return code, rows, err.getvalue()


def one(data: Source) -> Tuple[int, List[Row]]:
    code, rows, _ = run({"f.json": data})
    return code, rows


def has(rows: List[Row], check: str, severity: str, text: str) -> bool:
    return any(r["check"] == check and r["severity"] == severity and text in str(r["message"]) for r in rows)


def errors(rows: List[Row]) -> int:
    return sum(1 for r in rows if r["severity"] == "error")


class ClosingProrationCheckTests(unittest.TestCase):
    def test_base_loan_matches(self) -> None:
        code, rows = one(sheet())
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "per-diem", "info", "recomputed per diem 53.68 (half_up, /365)"))
        self.assertTrue(has(rows, "prepaid-days", "info", "14 day(s) from 2027-06-17 to 2027-07-01, total 751.52"))
        self.assertEqual(errors(rows), 0)

    def test_360_basis_half_up(self) -> None:
        code, rows = one(sheet(loan=loan(day_count="360"), pre=prepaid("54.43", 14, "6.875", "762.02")))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "per-diem", "info", "recomputed per diem 54.43 (half_up, /360)"))

    def test_360_basis_truncate(self) -> None:
        code, rows = one(sheet(loan=loan(day_count="360", per_diem_rounding="truncate"), pre=prepaid("54.42", 14, "6.875", "761.88")))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "per-diem", "info", "recomputed per diem 54.42 (truncate, /360)"))

    def test_sheet_declaring_365_but_showing_the_360_value_names_360(self) -> None:
        code, rows = one(sheet(pre=prepaid("54.43", 14, "6.875", "762.02")))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "per-diem", "error", "matches /360, sheet declares 365"))
        self.assertEqual(errors(rows), 1)

    def test_exact_total_is_751_54(self) -> None:
        code, rows = one(sheet(loan=loan(total_from="exact"), pre=prepaid("53.68", 14, "6.875", "751.54")))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "prepaid-days", "info", "total 751.54 (total_from exact)"))

    def test_exact_total_sheet_showing_751_52_fails(self) -> None:
        code, rows = one(sheet(loan=loan(total_from="exact")))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "prepaid-days", "error", "sheet shows 751.52, recomputed 751.54"))
        self.assertTrue(has(rows, "prepaid-days", "error", "the sheet declares exact"))

    def test_exact_total_preserves_half_cent_under_repeating_daily_rate(self) -> None:
        repeating = loan(principal="166667.00", annual_rate="6", first_payment_date="2027-08-01", day_count="360", total_from="exact")
        code, rows = one(sheet(closing_date="2027-06-01", loan=repeating, pre=prepaid("27.78", 30, "6", "833.34")))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "prepaid-days", "info", "total 833.34 (total_from exact)"))
        bad_code, bad_rows = one(sheet(closing_date="2027-06-01", loan=repeating, pre=prepaid("27.78", 30, "6", "833.33")))
        self.assertEqual(bad_code, 1)
        self.assertTrue(has(bad_rows, "prepaid-days", "error", "sheet shows 833.33, recomputed 833.34"))

    def test_leap_year_actual(self) -> None:
        code, rows = one(sheet(closing_date="2028-02-15", loan=loan(first_payment_date="2028-04-01", day_count="actual"), pre=prepaid("53.53", 15, "6.875", "802.95")))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "per-diem", "info", "recomputed per diem 53.53 (half_up, /actual=366)"))

    def test_leap_year_365(self) -> None:
        code, rows = one(sheet(closing_date="2028-02-15", loan=loan(first_payment_date="2028-04-01"), pre=prepaid("53.68", 15, "6.875", "805.20")))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "prepaid-days", "info", "15 day(s) from 2028-02-15 to 2028-03-01, total 805.20"))

    def test_negative_prepaid_interest(self) -> None:
        code, rows = one(sheet(closing_date="2027-06-03", loan=loan(first_payment_date="2027-07-01"), pre=prepaid("53.68", -2, "6.875", "-107.36")))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "prepaid-days", "info", "-2 day(s)"))

    def test_negative_shown_as_positive_fails(self) -> None:
        code, rows = one(sheet(closing_date="2027-06-03", loan=loan(first_payment_date="2027-07-01"), pre=prepaid("53.68", -2, "6.875", "107.36")))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "prepaid-days", "error", "negative amount is shown as positive"))

    def test_negative_shown_as_zero_fails(self) -> None:
        code, rows = one(sheet(closing_date="2027-06-03", loan=loan(first_payment_date="2027-07-01"), pre=prepaid("53.68", -2, "6.875", "0.00")))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "prepaid-days", "error", "negative amount is shown as zero"))

    def test_off_by_one_day_count_fails(self) -> None:
        code, rows = one(sheet(closing_date="2027-06-30", pre=prepaid("53.68", 0, "6.875", "0.00")))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "prepaid-days", "error", "sheet shows 0 days, recomputed 1 (off by one: the sheet is one day too few)"))

    def test_zero_days_show_zero(self) -> None:
        good = sheet(closing_date="2027-06-01", loan=loan(first_payment_date="2027-07-01"), pre=prepaid("53.68", 0, "6.875", "0.00"))
        self.assertEqual(one(good)[0], 0)
        code, rows = one(sheet(closing_date="2027-06-01", loan=loan(first_payment_date="2027-07-01"), pre=prepaid("53.68", 0, "6.875", None)))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "prepaid-days", "error", "amount is blank; 0 days must show 0.00"))
        code, rows = one(sheet(closing_date="2027-06-01", loan=loan(first_payment_date="2027-07-01"), pre=prepaid("53.68", 0, "6.875", "5.00")))
        self.assertTrue(has(rows, "prepaid-days", "error", "0 days must show 0.00, the sheet shows 5.00"))

    def test_rate_mismatch_fails(self) -> None:
        code, rows = one(sheet(pre=prepaid("53.68", 14, "6.5", "751.52")))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "prepaid-days", "error", "disclosed rate 6.5 differs from annual_rate 6.875"))

    def test_partial_cents_per_diem_fails(self) -> None:
        code, rows = one(sheet(pre=prepaid("53.6815", 14, "6.875", "751.52")))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "per-diem", "error", "53.6815 has partial cents"))

    def test_other_rounding_is_a_warning(self) -> None:
        code, rows = one(sheet(loan=loan(day_count="360"), pre=prepaid("54.42", 14, "6.875", "761.88")))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "per-diem", "warning", "54.42 is the truncated value, the sheet declares half_up"))

    def test_per_diem_matching_nothing_fails(self) -> None:
        code, rows = one(sheet(pre=prepaid("60.00", 14, "6.875", "840.00")))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "per-diem", "error", "matches neither the half-up value 53.68 nor the truncated value 53.68"))

    def test_disbursement_date_starts_the_interest(self) -> None:
        code, rows = one(sheet(disbursement_date="2027-06-20", pre=prepaid("53.68", 11, "6.875", "590.48")))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "prepaid-days", "info", "11 day(s) from 2027-06-20 to 2027-07-01"))

    def test_arrears_tax_buyer_owns_closing_day(self) -> None:
        code, rows = one(sheet([item()], [adj()]))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "proration-share", "info", "167 seller days and 198 buyer days of 365 (actual), seller share 3340.00"))

    def test_arrears_tax_seller_owns_closing_day(self) -> None:
        code, rows = one(sheet([item()], [adj(amount="3360.00")], closing_day_owner="seller"))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "proration-share", "info", "168 seller days"))

    def test_arrears_tax_30_360(self) -> None:
        code, rows = one(sheet([item(basis="30_360")], [adj(amount="3366.11")]))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "proration-share", "info", "166 seller days and 194 buyer days of 360 (30_360), seller share 3366.11"))

    def test_advance_tax_buyer_share(self) -> None:
        tax = item("School tax", "city_tax", "7320.00", "2027-07-01", "2028-06-30", True)
        code, rows = one(sheet([tax], [adj("School tax", "2260.00", ADVANCE, "2028-03-10 to 2028-06-30")], closing_date="2028-03-10", loan=loan(first_payment_date="2028-05-01"), pre=prepaid("53.68", 22, "6.875", "1180.96")))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "proration-share", "info", "253 seller days and 113 buyer days of 366 (actual), buyer share 2260.00"))

    def test_advance_tax_with_365_denominator_names_it(self) -> None:
        tax = item("School tax", "city_tax", "7320.00", "2027-07-01", "2028-06-30", True)
        code, rows = one(sheet([tax], [adj("School tax", "2266.19", ADVANCE, "2028-03-10 to 2028-06-30")], closing_date="2028-03-10", loan=loan(first_payment_date="2028-05-01"), pre=prepaid("53.68", 22, "6.875", "1180.96")))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "proration-share", "error", "disclosed 2266.19, recomputed 2260.00; matches a 365-day denominator on a 366-day period"))

    def test_closing_day_given_to_the_other_party_is_named(self) -> None:
        code, rows = one(sheet([item()], [adj(amount="3360.00")]))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "proration-share", "error", "matches the closing day given to the seller, the sheet declares closing_day_owner buyer"))

    def test_other_basis_is_named(self) -> None:
        code, rows = one(sheet([item()], [adj(amount="3366.11")]))
        self.assertTrue(has(rows, "proration-share", "error", "matches basis 30_360, the item declares actual"))

    def test_zero_length_30_360_period_exits_2(self) -> None:
        bad = item(start="2027-01-30", end="2027-01-30", basis="30_360")
        code, rows, err = run({"a.json": sheet(), "b.json": sheet([bad], [adj(amount="0.00")])})
        self.assertEqual((code, rows), (2, []))
        self.assertEqual(err, "error: b.json: items[0] has a zero-length period under 30_360" + chr(10))

    def test_actual_jan_30_mismatch_hint_skips_zero_length_30_360(self) -> None:
        one_day = item("One day", "county_tax", "100.00", "2027-01-30", "2027-01-30", False, "actual")
        code, rows, err = run({
            "a.json": sheet([one_day], [adj("One day", "50.00")], closing_date="2027-01-31",
                            loan=loan(first_payment_date="2027-03-01"), pre=prepaid("53.68", 1, "6.875", "53.68")),
            "b.json": sheet(),
        })
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(has(rows, "proration-share", "error", "One day: disclosed 50.00, recomputed 100.00"))
        self.assertTrue(any(r["file"] == "b.json" for r in rows))

    def test_direct_check_sheet_guards_zero_length_30_360_item(self) -> None:
        manual = Sheet(
            date(2027, 1, 31),
            None,
            "buyer",
            Loan(Decimal("285000.00"), Decimal("6.875"), date(2027, 3, 1), "365", "half_up", "disclosed_per_diem"),
            [Item("One day", "county_tax", Decimal("100.00"), date(2027, 1, 30), date(2027, 1, 30), False, "30_360")],
            Prepaid(Decimal("53.68"), 1, Decimal("6.875"), Decimal("53.68")),
            [],
        )
        found = check_sheet(manual)
        self.assertTrue(any(f.check == "proration-share" and f.severity == "error" and "0 days under 30_360" in f.message for f in found))

    def test_hoa_share(self) -> None:
        hoa = item("HOA", "hoa", "300.00", "2027-06-01", "2027-06-30", True)
        code, rows = one(sheet([hoa], [adj("HOA", "140.00", ADVANCE, "2027-06-17 to 2027-06-30")]))
        self.assertEqual(code, 0)
        self.assertTrue(has(rows, "proration-share", "info", "16 seller days and 14 buyer days of 30 (actual), buyer share 140.00"))

    def test_hoa_needs_no_period_text(self) -> None:
        hoa = item("HOA", "hoa", "300.00", "2027-06-01", "2027-06-30", True)
        code, rows = one(sheet([hoa], [adj("HOA", "140.00", ADVANCE, "")]))
        self.assertEqual(code, 0)

    def test_missing_adjustment_fails(self) -> None:
        code, rows = one(sheet([item()], []))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "proration-share", "error", "no adjustment is disclosed, recomputed 3340.00"))

    def test_adjustment_without_item_fails(self) -> None:
        code, rows = one(sheet([], [adj("Mystery")]))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "proration-share", "error", "Mystery: adjustment matches no item"))

    def test_arrears_tax_under_advance_section_fails(self) -> None:
        code, rows = one(sheet([item()], [adj(section=ADVANCE)]))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "direction", "error", "belongs under unpaid_by_seller"))

    def test_advance_item_under_unpaid_section_fails(self) -> None:
        hoa = item("HOA", "hoa", "300.00", "2027-06-01", "2027-06-30", True)
        code, rows = one(sheet([hoa], [adj("HOA", "140.00", UNPAID, "")]))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "direction", "error", "belongs under paid_by_seller_in_advance"))

    def test_negative_adjustment_fails(self) -> None:
        code, rows = one(sheet([item()], [adj(amount="-3340.00")]))
        self.assertTrue(has(rows, "direction", "error", "amount -3340.00 is negative in unpaid_by_seller"))

    def test_county_tax_with_empty_period_text_fails(self) -> None:
        code, rows = one(sheet([item()], [adj(text="")]))
        self.assertEqual(code, 1)
        self.assertTrue(has(rows, "direction", "error", "a county_tax adjustment must state the time period"))

    def test_malformed_json_exits_2(self) -> None:
        code, rows, err = run({"f.json": "{" + chr(34) + "closing_date"})
        self.assertEqual((code, rows, err), (2, [], "error: f.json: not valid JSON" + chr(10)))

    def test_missing_closing_day_owner_exits_2(self) -> None:
        data = sheet()
        del data["closing_day_owner"]
        code, rows, err = run({"f.json": data})
        self.assertEqual((code, rows, err), (2, [], "error: f.json: the file is missing closing_day_owner" + chr(10)))

    def test_unknown_field_exits_2(self) -> None:
        code, rows, err = run({"f.json": sheet(extra="x")})
        self.assertEqual(code, 2)
        self.assertIn("unknown field: extra", err)

    def test_json_decimal_number_exits_2(self) -> None:
        code, rows, err = run({"f.json": chr(123) + chr(34) + "closing_date" + chr(34) + ": 1.5" + chr(125)})
        self.assertEqual((code, rows, err), (2, [], "error: f.json: not valid JSON" + chr(10)))
        data = sheet(loan=loan(principal=285000))
        self.assertIn("loan.principal must be a decimal string", run({"f.json": data})[2])

    def test_bad_dates_exit_2(self) -> None:
        self.assertIn("closing_date must be a real date", run({"f.json": sheet(closing_date="2027-02-30")})[2])
        self.assertIn("closing_date must be a real date", run({"f.json": sheet(closing_date="20270617")})[2])
        self.assertIn("must be the 1st of a month", run({"f.json": sheet(loan=loan(first_payment_date="2027-08-02"))})[2])
        self.assertIn("period_end is before period_start", run({"f.json": sheet([item(start="2027-12-31", end="2027-01-01")])})[2])

    def test_paid_by_seller_must_be_a_boolean(self) -> None:
        bad = item()
        bad["paid_by_seller"] = "yes"
        self.assertIn("paid_by_seller must be true or false", run({"f.json": sheet([bad])})[2])

    def test_usage_errors_exit_2(self) -> None:
        usage = "error: expected [--json] SHEET.json..." + chr(10)
        for argv in ([], ["--json"], ["--bogus", "f.json"], ["--json", "--json", "f.json"]):
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(main(argv, out, err, lambda path: ""), 2)
            self.assertEqual((out.getvalue(), err.getvalue()), ("", usage))

    def test_unreadable_file_exits_2(self) -> None:
        code, rows, err = run({"a.json": sheet()}, ["missing.json"])
        self.assertEqual((code, rows, err), (2, [], "error: missing.json: cannot read the file" + chr(10)))

    def test_no_partial_output_when_a_later_file_is_bad(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        files = {"a.json": json.dumps(sheet()), "b.json": "[]"}
        code = main(["a.json", "b.json"], out, err, lambda path: files[path])
        self.assertEqual((code, out.getvalue()), (2, ""))
        self.assertEqual(err.getvalue(), "error: b.json: the top level must be a JSON object" + chr(10))

    def test_json_rows_have_the_documented_keys(self) -> None:
        code, rows = one(sheet())
        self.assertTrue(all(sorted(r) == ["check", "file", "message", "rule", "severity"] for r in rows))
        self.assertEqual([r["check"] for r in rows], ["per-diem", "prepaid-days"])

    def test_text_line_shape(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(main(["f.json"], out, err, lambda path: json.dumps(sheet())), 0)
        first = out.getvalue().split(chr(10))[0]
        self.assertEqual(first, "f.json per-diem info: recomputed per diem 53.68 (half_up, /365) [1026.37(o)(4)(i)(A) cmt 37(o)(4)(i)(A)-1]")

    def test_date_helpers(self) -> None:
        self.assertEqual(month_before(date(2027, 8, 1)), date(2027, 7, 1))
        self.assertEqual(month_before(date(2028, 1, 1)), date(2027, 12, 1))
        self.assertEqual(d360(date(2027, 1, 1), date(2028, 1, 1)), 360)
        self.assertEqual(d360(date(2027, 1, 31), date(2027, 3, 31)), 60)
        self.assertEqual(round_div(5, 2), 3)
        self.assertEqual(round_div(4, 3), 1)

    def test_committed_samples(self) -> None:
        expected = {"base": 0, "advance-tax-365": 1, "advance-tax-ok": 0, "empty-period-text": 1, "exact-wrong-total": 1, "leap-actual": 0,
                    "malformed": 2, "missing-owner": 2, "negative-shown-positive": 1, "off-by-one": 1, "per-diem-wrong-basis": 1,
                    "wrong-section": 1}
        self.assertEqual(sorted(expected), sorted(n[:-5] for n in os.listdir(SAMPLES)))
        for name, code in expected.items():
            out, err = io.StringIO(), io.StringIO()
            self.assertEqual(main([os.path.join(SAMPLES, name + ".json")], out, err), code, name)
