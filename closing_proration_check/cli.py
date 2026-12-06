import json
import sys
from typing import Callable, List, NamedTuple, Optional, TextIO

from .loader import parse_document
from .model import MAX_FILE_BYTES, Finding, InputError
from .rules import check_sheet

USAGE = "expected [--json] SHEET.json..."
Reader = Callable[[str], str]


class Options(NamedTuple):
    as_json: bool
    files: List[str]


class Row(NamedTuple):
    file: str
    finding: Finding


def read_file(path: str) -> str:
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise InputError("cannot read the file")
    if len(raw) > MAX_FILE_BYTES:
        raise InputError("the file is over %d bytes" % MAX_FILE_BYTES)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("the file is not UTF-8 text")


def parse_args(argv: List[str]) -> Options:
    as_json = False
    files: List[str] = []
    for arg in argv:
        if arg == "--json" and not as_json:
            as_json = True
        elif arg.startswith("--"):
            raise InputError(USAGE)
        else:
            files.append(arg)
    if not files:
        raise InputError(USAGE)
    return Options(as_json, files)


def render_text(rows: List[Row]) -> str:
    return "".join("%s %s %s: %s [%s]%s" % (r.file, r.finding.check, r.finding.severity, r.finding.message, r.finding.rule, chr(10)) for r in rows)


def render_json(rows: List[Row]) -> str:
    items = [{"file": r.file, "check": r.finding.check, "severity": r.finding.severity, "message": r.finding.message, "rule": r.finding.rule} for r in rows]
    return json.dumps(items, indent=2) + chr(10)


def main(argv: List[str], out: Optional[TextIO] = None, err: Optional[TextIO] = None, reader: Reader = read_file) -> int:
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    current = ""
    try:
        options = parse_args(argv)
        rows: List[Row] = []
        for path in options.files:
            current = path
            rows.extend(Row(path, f) for f in check_sheet(parse_document(reader(path))))
    except InputError as problem:
        prefix = "" if current == "" else current + ": "
        err.write("error: %s%s%s" % (prefix, problem, chr(10)))
        return 2
    out.write(render_json(rows) if options.as_json else render_text(rows))
    return 1 if any(r.finding.severity == "error" for r in rows) else 0


def main_cli() -> int:
    return main(sys.argv[1:])
