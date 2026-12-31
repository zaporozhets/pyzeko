"""Command line interface.

    python3 -m pyzeko                       start the GUI
    python3 -m pyzeko series                list available tables
    python3 -m pyzeko encode --series E39 --date 1996-02 --type DD41 \\
            --sa 302,411,534 --sup MA96,LCM5 [--vin WBA...] [--pdf out.pdf]
    python3 -m pyzeko decode 53410000-W 00000A000C00C4C0-S 0000002445-U --series E39 [--bits]
    python3 -m pyzeko --lang de ...          show the original German descriptions
    python3 -m pyzeko check C1 53410000      (or C2/C3/FP <value>)
"""

from __future__ import annotations

import argparse
import re
import sys

from . import i18n, report
from .engine import ZekoError, determine, interpret
from .zcs import ZCS, chk, parse_key, parse_vin
from .zst import get_table, list_tables


def _split(v: str | None) -> list[str]:
    return [x for x in re.split(r"[,\s;]+", v or "") if x]


def _date(s: str) -> tuple[int, int]:
    m = re.fullmatch(r"(\d{4})-(\d{1,2})|(\d{1,2})[./](\d{2}|\d{4})", s.strip())
    if not m:
        raise argparse.ArgumentTypeError("date must be YYYY-MM or MM/YY or MM/YYYY")
    if m.group(1):
        y, mo = int(m.group(1)), int(m.group(2))
    else:
        mo, y = int(m.group(3)), int(m.group(4))
        if y < 100:
            y += 1900 if y >= 50 else 2000
    if not 1 <= mo <= 12:
        raise argparse.ArgumentTypeError("month must be 1-12")
    return y, mo


def _vin(s: str | None) -> str | None:
    if not s:
        return None
    vin, c = parse_vin(s)
    from .zcs import vin_check
    if c is not None and c != vin_check(vin):
        print(f"warning: VIN check char {c} is wrong, expected {vin_check(vin)}", file=sys.stderr)
    return vin


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pyzeko", description="BMW ZCS determination / interpretation")
    ap.add_argument("--data", help="directory with *ZST.000 tables (default: ./Data)")
    ap.add_argument("--lang", choices=i18n.LANGUAGES, default="en",
                    help="language of table descriptions (default: en)")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("gui", help="start the GUI (default)")
    sub.add_parser("series", help="list tables")

    e = sub.add_parser("encode", help="determine a ZCS")
    e.add_argument("--series", default="E39")
    e.add_argument("--date", required=True, type=_date, help="production date YYYY-MM")
    e.add_argument("--type", required=True, help="type key, e.g. DD41")
    e.add_argument("--sa", help="SA/LA codes, comma separated")
    e.add_argument("--sup", help="supplement keys, comma separated")
    e.add_argument("--vin")
    e.add_argument("--strict", action="store_true", help="fail on unknown/invalid codes")
    e.add_argument("--report", help="write text report to file")
    e.add_argument("--pdf", help="write barcode PDF")

    d = sub.add_parser("decode", help="interpret a ZCS")
    d.add_argument("gm")
    d.add_argument("sa")
    d.add_argument("vn")
    d.add_argument("--series", default="E39")
    d.add_argument("--vin")
    d.add_argument("--report", help="write text report to file")
    d.add_argument("--pdf", help="write barcode PDF")
    d.add_argument("--bits", action="store_true",
                   help="also list every set SA/VN bit with its meaning")

    c = sub.add_parser("check", help="compute a check character")
    c.add_argument("prefix", choices=["C1", "C2", "C3", "FP"])
    c.add_argument("value")

    a = ap.parse_args(argv)
    i18n.set_language(a.lang)
    if a.cmd in (None, "gui"):
        from .gui import run
        return run(a.data)

    try:
        if a.cmd == "series":
            for s, p in list_tables(a.data).items():
                t = get_table(s, a.data)
                ok = "ok" if t.checksum_ok else "BAD"
                print(f"{s}  index {t.index:<3} updated {t.updated}  checksum {ok}  {p}")
            return 0
        if a.cmd == "check":
            v = re.sub(r"[\s\-]", "", a.value.upper())
            print(chk(a.prefix + v))
            return 0
        if a.cmd == "encode":
            t = get_table(a.series, a.data)
            vin = _vin(a.vin)
            res = determine(t, a.date[0], a.date[1], a.type, _split(a.sa), _split(a.sup), a.strict)
            text = report.determination_report(t, res, vin)
            zcs = res.zcs
        else:
            t = get_table(a.series, a.data)
            vin = _vin(a.vin)
            keys = [parse_key("C1", a.gm), parse_key("C2", a.sa), parse_key("C3", a.vn)]
            bad = [k for k in keys if not k.ok]
            for k in bad:
                print(f"warning: {k.which} check char {k.check} is wrong, expected {k.expected}",
                      file=sys.stderr)
            zcs = ZCS(keys[0].hex, keys[1].hex, keys[2].hex)
            text = report.interpretation_report(t, interpret(t, zcs), vin, with_bits=a.bits)
        print(text, end="")
        if a.report:
            with open(a.report, "w", encoding="utf-8") as f:
                f.write(text)
        if a.pdf:
            from PyQt5.QtWidgets import QApplication
            _app = QApplication.instance() or QApplication(["pyzeko"])
            report.save_barcode_pdf(a.pdf, f"ZCS {t.series}", zcs, vin)
            print(f"barcodes written to {a.pdf}")
        return 0
    except (ZekoError, ValueError, KeyError) as ex:
        print(f"error: {ex}", file=sys.stderr)
        return 2
