"""Text reports and Code-39 barcodes (the original printed ZCS as Code 39)."""

from __future__ import annotations

import datetime

from . import i18n
from .engine import BitInfo, Determination, Interpretation, bit_hex, bit_map, bits
from .typeinfo import decode_type
from .zcs import ZCS, vin_check
from .zst import Table, fmt_zdate

# Code 39: 9 elements (bar, space, bar, ...), '1' = wide
CODE39 = {
    "0": "000110100", "1": "100100001", "2": "001100001", "3": "101100000",
    "4": "000110001", "5": "100110000", "6": "001110000", "7": "000100101",
    "8": "100100100", "9": "001100100", "A": "100001001", "B": "001001001",
    "C": "101001000", "D": "000011001", "E": "100011000", "F": "001011000",
    "G": "000001101", "H": "100001100", "I": "001001100", "J": "000011100",
    "K": "100000011", "L": "001000011", "M": "101000010", "N": "000010011",
    "O": "100010010", "P": "001010010", "Q": "000000111", "R": "100000110",
    "S": "001000110", "T": "000010110", "U": "110000001", "V": "011000001",
    "W": "111000000", "X": "010010001", "Y": "110010000", "Z": "011010000",
    "-": "010000101", ".": "110000100", " ": "011000100", "$": "010101000",
    "/": "010100010", "+": "010001010", "%": "000101010", "*": "010010100",
}


def code39_modules(text: str, ratio: int = 3) -> list[tuple[bool, int]]:
    """Return [(is_bar, width_in_narrow_units), ...] including start/stop '*'."""
    out: list[tuple[bool, int]] = []
    for n, ch in enumerate("*" + text.upper() + "*"):
        if ch not in CODE39:
            raise ValueError(f"character {ch!r} not encodable in Code 39")
        if n:
            out.append((False, 1))  # inter-character gap
        for i, w in enumerate(CODE39[ch]):
            out.append((i % 2 == 0, ratio if w == "1" else 1))
    return out


# ----------------------------------------------------------------------------

def _keys_block(zcs: ZCS, vin: str | None) -> list[str]:
    a, b, c = zcs.formatted()
    lines = []
    if vin:
        lines.append(f"  VIN      : {vin}  (check {vin_check(vin)})")
    lines += [f"  C1  GM   : {a}", f"  C2  SA   : {b}", f"  C3  VN   : {c}"]
    return lines


def _head(table: Table, title: str) -> list[str]:
    now = datetime.datetime.now().strftime("%d.%m.%Y %H:%M")
    return [
        f"ZEKO (pyzeko) – {title}",
        f"Series {table.series}  table {table.name or table.series} index {table.index}"
        f"  updated {table.updated}  {now}",
        "=" * 78,
    ]


def _row_line(role: str, r) -> str:
    asw = " ".join(r.asw)
    when = f" [{r.date_label()}]" if r.switch else ""
    return f"  {role:<11} {r.key:<5} {asw:<32} {i18n.desc(r)}{when}"


def _type_block(tr) -> list[str]:
    L = [f"  Type     : {tr.key}  {' '.join(tr.asw)}  {i18n.desc(tr)}"]
    for label, value in decode_type(tr).lines()[1:]:
        L.append(f"    {label:<15}: {value}")
    return L


def bit_meaning(bi: BitInfo) -> str:
    """Plain-text meaning of one bit: keyword names, else the setting row."""
    parts = []
    for kw in bi.keywords:
        info = i18n.asw_info(kw)
        parts.append(f"{kw} = {info['name']}" if info else kw)
    text = "; ".join(parts)
    if bi.hint and text:
        text = f"probably {text}"
    if not text and bi.rows:
        r = bi.rows[0]
        text = f"{r.key}: {i18n.desc(r)}"
    return text or "(unknown)"


def bit_source(bi: BitInfo) -> str:
    keys = [r.key for r in bi.rows if r.key != bi.source]
    return f"{bi.source} {', '.join(keys)}" if keys else bi.source


def _bitmap_block(bmap: list[BitInfo]) -> list[str]:
    L = ["", "Bit map (every set SA/VN bit):",
         f"  {'Key':<3} {'Mask':<16}  {'Source':<20} Meaning"]
    for bi in bmap:
        flag = "" if bi.explained else "  <-- unexplained"
        L.append(f"  {bi.key:<3} {bi.mask:<16}  {bit_source(bi):<20} {bit_meaning(bi)}{flag}")
    return L


def glossary(keywords) -> list[str]:
    L = []
    for kw in sorted(set(keywords)):
        info = i18n.asw_info(kw)
        if info:
            L.append(f"  {kw:<16} {info['name']} – {info['info']}")
    return L


def _glossary_block(rows, extra=()) -> list[str]:
    kws = [k for r in rows if r.section != "TYP" for k in r.asw] + list(extra)
    g = glossary(kws)
    return (["", "Option keywords:"] + g) if g else []


def determination_report(table: Table, d: Determination, vin: str | None = None) -> str:
    L = _head(table, "coding key determination")
    L += _type_block(d.type_row)
    L += [f"  Date     : {fmt_zdate(d.prod)}", ""]
    L += _keys_block(d.zcs, vin)
    L += ["", "Contributions:"]
    for c in d.trace:
        L.append(_row_line(c.role, c.row) + ("  (no coding effect)" if c.row.flag == "0" else ""))
    if d.warnings:
        L += ["", "Warnings:"] + [f"  - {w}" for w in d.warnings]
    L += _glossary_block([c.row for c in d.trace])
    return "\n".join(L) + "\n"


def interpretation_report(table: Table, it: Interpretation, vin: str | None = None,
                          with_bits: bool = True) -> str:
    L = _head(table, "coding key interpretation")
    L += _keys_block(it.zcs, vin)
    L.append("")
    if it.type_row:
        tr = it.type_row
        L += _type_block(tr)
        others = [k for k in it.type_candidates if k != tr.key]
        if others:
            L.append(f"             (same GM type code: {', '.join(others)})")
        L.append(f"  Date     : {it.date_range_label()}  (inferred)")
        if it.gvn:
            L.append(f"  GVN      : {it.gvn.date_label()}  {i18n.desc(it.gvn)}")
    else:
        L.append("  Type     : not identified")
    L += ["", "Options found:"]
    for m in it.matches:
        L.append(_row_line(m.role, m.row))
    if not it.matches:
        L.append("  (none)")
    if it.unexplained_sa or it.unexplained_vn or it.unexplained_gm.strip("0"):
        L += ["", "Bits not explained by the table at this date:"]
        for b in bits(it.unexplained_sa, 16):
            L.append(f"  SA bit {bit_hex(b, 16)}")
        for b in bits(it.unexplained_vn, 10):
            L.append(f"  VN bit {bit_hex(b, 10)}")
        if it.unexplained_gm.strip("0"):
            L.append(f"  GM digits {it.unexplained_gm}")
    for n in it.notes:
        L.append(f"  note: {n}")
    bmap: list[BitInfo] = []
    if with_bits and it.type_row is not None:
        bmap = bit_map(table, it.zcs, it)
        L += _bitmap_block(bmap)
    L += _glossary_block([m.row for m in it.matches], [k for b in bmap for k in b.keywords])
    return "\n".join(L) + "\n"


# ----------------------------------------------------------------------------
# printing (Qt imported lazily so the CLI works without a display)

def barcode_items(zcs: ZCS, vin: str | None) -> list[tuple[str, str]]:
    a, b, c = zcs.formatted()
    items = []
    if vin:
        items.append((f"VIN {vin}  check {vin_check(vin)}", vin + vin_check(vin)))
    items += [(f"C1 GM {a}", zcs.gm + zcs.c1),
              (f"C2 SA {b}", zcs.sa + zcs.c2),
              (f"C3 VN {c}", zcs.vn + zcs.c3)]
    return items


def paint_barcodes(printer, title: str, items: list[tuple[str, str]]) -> None:
    from PyQt6.QtCore import QRectF, Qt
    from PyQt6.QtGui import QFont, QPainter
    from PyQt6.QtPrintSupport import QPrinter

    p = QPainter(printer)
    try:
        page = printer.pageRect(QPrinter.Unit.DevicePixel)
        dpi = printer.resolution()
        mm = dpi / 25.4
        x0, y = 15 * mm, 15 * mm
        p.setFont(QFont("Sans", 14, QFont.Weight.Bold))
        p.drawText(QRectF(x0, y, page.width() - 2 * x0, 10 * mm), Qt.AlignmentFlag.AlignLeft, title)
        y += 14 * mm
        narrow = 0.33 * mm
        for label, payload in items:
            p.setFont(QFont("Monospace", 11))
            p.drawText(QRectF(x0, y, page.width(), 7 * mm), Qt.AlignmentFlag.AlignLeft, label)
            y += 7 * mm
            x = x0
            h = 14 * mm
            for is_bar, w in code39_modules(payload):
                width = w * narrow
                if is_bar:
                    p.fillRect(QRectF(x, y, width, h), Qt.GlobalColor.black)
                x += width
            y += h + 2 * mm
            p.setFont(QFont("Monospace", 9))
            p.drawText(QRectF(x0, y, page.width(), 6 * mm), Qt.AlignmentFlag.AlignLeft, f"*{payload}*")
            y += 12 * mm
    finally:
        p.end()


def save_barcode_pdf(path: str, title: str, zcs: ZCS, vin: str | None = None) -> None:
    from PyQt6.QtPrintSupport import QPrinter

    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(path)
    paint_barcodes(printer, title, barcode_items(zcs, vin))
