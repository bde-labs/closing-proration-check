# closing-proration-check

Recheck synthetic closing-sheet per diem, prepaid days, and prorations.

[![Checks](https://github.com/bde-labs/closing-proration-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/closing-proration-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing on your own file
uvx --from git+https://github.com/bde-labs/closing-proration-check closing-proration-check path/to/sheet.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/closing-proration-check
closing-proration-check path/to/sheet.json

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/closing-proration-check.git && cd closing-proration-check
python3 -B -m closing_proration_check samples/base.json
```

The bundled sample exits 0:

```
samples/base.json per-diem info: recomputed per diem 53.68 (half_up, /365) [1026.37(o)(4)(i)(A) cmt 37(o)(4)(i)(A)-1]
samples/base.json prepaid-days info: 14 day(s) from 2027-06-17 to 2027-07-01, total 751.52 (total_from disclosed_per_diem) [1026.38(g)(2)]
samples/base.json proration-share info: County tax 2027: 167 seller days and 198 buyer days of 365 (actual), seller share 3340.00 [convention]
samples/base.json proration-share info: HOA dues June 2027: 16 seller days and 14 buyer days of 30 (actual), buyer share 140.00 [convention]
```

An offline checker for made-up mortgage closing sheets. It reads a JSON file and redoes the day-count math a closing agent does: the daily interest amount (per diem), the number of prepaid-interest days and the total (including a negative total, which is a credit), and the seller and buyer shares of property tax, assessment and HOA periods. It then checks that each amount is in the right Closing Disclosure section and explains every mismatch in plain words. It only reads the files you name: no network, no writing.

**This is an engineering demo on made-up closings. It is not legal, tax or financial advice.** The closing-day owner, the day-count basis and the rounding come from the contract, the note and local practice; this tool makes you declare them instead of guessing.

## Run

```
python3 -B -m closing_proration_check [--json] SHEET.json...
bash check
```

Output: one line per finding, `<file> <check-id> <severity>: <message> [rule]`. `[rule]` is a cite such as `1026.38(g)(2)` (12 CFR part 1026) or `convention`. Exit 1 if any finding is an `error`, 0 otherwise, 2 (nothing on stdout, one `error:` line on stderr) for an unreadable or invalid file. `--json` prints a list of objects with the keys `file`, `check`, `severity`, `message`, `rule`.

## File

Money and rates are decimal strings (for example `"285000.00"`, `"6.875"` for percent); dates are `YYYY-MM-DD`. Any other field, a JSON decimal number, a bad date or a missing field exits 2.

- `closing_date`, optional `disbursement_date` (interest starts here if present), `closing_day_owner` (`buyer` or `seller`).
- `loan`: `principal`, `annual_rate` (percent), `first_payment_date` (the 1st of a month), `day_count` (`365`, `360` or `actual`), `per_diem_rounding` (`half_up` or `truncate`), `total_from` (`disclosed_per_diem` or `exact`).
- `items`: periodic items with `name`, `kind` (`city_tax`, `county_tax`, `assessment`, `hoa`, `other`), `amount`, `period_start`, `period_end` (inclusive), `paid_by_seller` (true or false) and `basis` (`actual` or `30_360`). A `30_360` item whose inclusive period has zero 30/360 days (for example the 30th alone in a 31-day month) exits 2.
- `disclosed`: `prepaid_interest` (`per_diem`, `days`, `rate`, `amount`, where `amount` may be `null` for a blank) and `adjustments` (`name`, `amount`, `section`, `period_text`). `section` is `paid_by_seller_in_advance` or `unpaid_by_seller`. An adjustment is matched to an item by its exact `name`.

## Conventions

- Prepaid days = the first day of the month before `first_payment_date`, minus the `disbursement_date` (or `closing_date`), in calendar days. This counts the closing day and can be zero or negative.
- `actual` means 366 when the closing year is a leap year, else 365. The `actual` proration basis is the item's inclusive period length; `30_360` counts 30-day months.
- The seller owns the period start through the day before closing when `closing_day_owner` is `buyer`, and through the closing day when it is `seller`.
- Under `total_from` `disclosed_per_diem` the total is the disclosed per diem times the days; under `exact` it is the unrounded daily interest times the days, rounded half up once.
- A proration is rounded half up to cents once, at the end. Unpaid items show the seller's share under `unpaid_by_seller`; items the seller paid in advance show the buyer's share under `paid_by_seller_in_advance`.

## Checks

`per-diem` (no partial cents, the declared basis; another matching basis is named), `prepaid-days` (days, total, a negative total shown as positive or zero, 0 days showing 0.00, the rate), `proration-share` (each item's share, with a hint for a 365-day denominator, the other closing-day owner or the other basis) and `direction` (section, sign and a period text on tax and assessment lines).

## Not covered

Unbilled taxes, supplemental assessments, escrows, holdbacks, insurance, tolerance buckets and APR.

## Contributing

Bug reports and sanitized fixtures are welcome. Open an [issue](https://github.com/bde-labs/closing-proration-check/issues) or start a [discussion](https://github.com/bde-labs/closing-proration-check/discussions). Run `bash check` from the repository root to verify all tests offline.
