"""Parser for ZEKO coding-key tables (``Data/<series>ZST.000``).

Line grammar (mixed cp850/latin-1, see decode_line; CRLF)::

    ;...                          comment
    I <index>                     table index
    U <yyyymmddhhmmss>            last update
    V <filename>                  version / file name
    B SALA|TYP|ZUSATZ             starts a section
    G            GM SA VN F ...   current basic version (GVN), informational
    C <xx>                        XOR of all preceding bytes
    [H |E |A |T ]KEY [N|V MMYY] GM(8) SA(16) VN(10) FLAG [ASW ...] //comment

``H``/``A`` rows are date-gated variants, ``E`` rows are "E-Worte"
(selectable supplements). ``N`` = valid from that month, ``V`` = valid
before that month. FLAG ``1`` = coding relevant, ``0`` = no coding
contribution, ``S`` = disabled (standard equipment / not selectable).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

SALA, TYP, ZUSATZ = "SALA", "TYP", "ZUSATZ"
UNDATED = 0x7FFF  # priority value ZEKO gives rows without a date switch

_ROW_RE = re.compile(
    r"^(?:([HEAT]) )?\s*(\S+)\s+(?:([NV])(\d{4})\s+)?"
    r"([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{16})\s+([0-9A-Fa-f]{10})\s+(\S)(.*)$"
)
_G_RE = re.compile(r"^G\s+([0-9A-Fa-f]{8})\s+([0-9A-Fa-f]{16})\s+([0-9A-Fa-f]{10})\s+(\S)(.*)$")


def zdate_from_mmyy(mmyy: str) -> int:
    """Convert a table date 'MMYY' to ZEKO's sortable number.

    ZEKO builds the string ``c YY MM`` where c is 0 for years 50-99 and 1 for
    00-49, then compares the numbers (exe 0xa714).
    """
    mm, yy = mmyy[:2], mmyy[2:4]
    c = 0 if yy[0] > "4" else 1
    return c * 10000 + int(yy) * 100 + int(mm)


def zdate(year: int, month: int) -> int:
    yy = year % 100
    return (0 if yy >= 50 else 1) * 10000 + yy * 100 + month


def zdate_to_ym(z: int) -> tuple[int, int]:
    c, yy, mm = z // 10000, (z // 100) % 100, z % 100
    return (1900 + yy if c == 0 else 2000 + yy), mm


def fmt_zdate(z: int) -> str:
    y, m = zdate_to_ym(z)
    return f"{m:02d}/{y}"


@dataclass
class Row:
    section: str
    kind: str          # '', 'H', 'E', 'A' or 'T'
    key: str
    switch: str        # '', 'N' or 'V'
    date: str          # 'MMYY' or ''
    gm: str            # 8 hex digits
    sa: str            # 16 hex digits
    vn: str            # 10 hex digits
    flag: str          # '1', '0' or 'S'
    asw: list[str]
    comment: str
    lineno: int
    index: int = 0

    @property
    def zdate(self) -> int | None:
        return zdate_from_mmyy(self.date) if self.date else None

    @property
    def sa_int(self) -> int:
        return int(self.sa, 16)

    @property
    def vn_int(self) -> int:
        return int(self.vn, 16)

    @property
    def gm_int(self) -> int:
        return int(self.gm, 16)

    @property
    def is_zero(self) -> bool:
        return not (self.gm_int or self.sa_int or self.vn_int)

    @property
    def is_gvn(self) -> bool:
        return self.section == ZUSATZ and self.key == "GVN"

    @property
    def description(self) -> str:
        return self.comment.split("//")[0].strip()

    def date_label(self) -> str:
        if not self.switch:
            return ""
        word = "from" if self.switch == "N" else "before"
        return f"{word} {fmt_zdate(self.zdate)}"


@dataclass
class Table:
    path: str
    series: str
    index: str = ""
    updated: str = ""
    name: str = ""
    header: list[str] = field(default_factory=list)
    gvn_current: Row | None = None
    rows: list[Row] = field(default_factory=list)
    checksum_stored: int | None = None
    checksum_calc: int | None = None
    warnings: list[str] = field(default_factory=list)
    _resolved: dict = field(default_factory=dict, repr=False)

    @property
    def checksum_ok(self) -> bool:
        return self.checksum_stored is not None and self.checksum_stored == self.checksum_calc

    def section(self, name: str) -> list[Row]:
        return [r for r in self.rows if r.section == name]

    def keys(self, section: str) -> list[str]:
        seen: dict[str, None] = {}
        for r in self.rows:
            if r.section == section:
                seen.setdefault(r.key, None)
        return list(seen)

    def boundaries(self) -> list[int]:
        return sorted({r.zdate for r in self.rows if r.zdate is not None})

    # ------------------------------------------------------------------
    def resolve(self, prod: int) -> Resolved:
        """Apply ZEKO's date logic (exe 0xaf00-0xb2b2, 0xa804).

        A row is excluded when its flag is 'S', when its date switch does not
        hold for the production date (N: row <= prod, V: row > prod), or when
        another active row of the same key and category is closer to the
        production date (|row - prod| smaller; undated rows count as 0x7FFF,
        ties go to the earlier line).
        """
        if prod not in self._resolved:
            self._resolved[prod] = self._resolve(prod)
        return self._resolved[prod]

    def _resolve(self, prod: int) -> Resolved:
        dist: dict[int, int] = {}
        active: list[Row] = []
        for r in self.rows:
            if r.flag == "S":
                continue
            z = r.zdate
            if z is None:
                d = UNDATED
            else:
                diff = z - prod
                if r.switch == "N" and diff > 0:
                    continue
                if r.switch == "V" and diff <= 0:
                    continue
                d = abs(diff)
            dist[r.index] = d
            active.append(r)

        best: dict[tuple, Row] = {}
        for r in active:
            g = _group(r)
            cur = best.get(g)
            if cur is None or dist[r.index] < dist[cur.index]:
                best[g] = r
        winners = {id(r) for r in best.values()}
        return Resolved(self, prod, [r for r in active if id(r) in winners])


def _group(r: Row) -> tuple:
    if r.section == ZUSATZ:
        return (r.section, r.key, r.kind)
    return (r.section, r.key)


@dataclass
class Resolved:
    """The rows of a table that are in force for one production date."""

    table: Table
    prod: int
    rows: list[Row]

    def find(self, section: str, key: str) -> list[Row]:
        return [r for r in self.rows if r.section == section and r.key == key]

    def gvn(self) -> Row | None:
        g = [r for r in self.rows if r.is_gvn]
        return g[0] if g else None

    def types(self) -> list[Row]:
        return [r for r in self.rows if r.section == TYP]

    def salas(self) -> list[Row]:
        return [r for r in self.rows if r.section == SALA]

    def supplements(self, include_hidden: bool = False) -> list[Row]:
        """ZUSATZ rows offered for selection.

        ZEKO hides all-zero rows with flag 1 ("ausblenden fuer ZEKO", exe 0xa2e4)
        and never offers the GVN rows.
        """
        out = []
        for r in self.rows:
            if r.section != ZUSATZ or r.is_gvn:
                continue
            if not include_hidden and r.is_zero and r.flag == "1":
                continue
            out.append(r)
        return out


def _xor(data: bytes) -> int:
    x = 0
    for b in data:
        x ^= b
    return x


_RUN_RE = re.compile(rb"([\x80-\xff])\1\1+")


def decode_line(b: bytes) -> str:
    """Decode one table line.

    The tables were edited with both DOS (cp850) and Windows (latin-1) editors,
    sometimes within one line. Bytes 0x80-0x9F only exist in cp850 text, runs of
    identical high bytes are cp850 box-drawing separators, 0xE1 is cp850 'ß'
    (latin-1 'á' never occurs in German text) and 0xF8 is the degree sign.
    Everything else is read as latin-1.
    """
    if max(b, default=0) < 0x80:
        return b.decode("ascii")
    runs = set()
    for m in _RUN_RE.finditer(b):
        runs.update(range(m.start(), m.end()))
    out = []
    for i, x in enumerate(b):
        if x < 0x80:
            out.append(chr(x))
        elif i in runs or x < 0xA0:
            out.append(bytes([x]).decode("cp850"))
        elif x == 0xE1:
            out.append("ß")
        elif x == 0xF8:
            out.append("°")
        else:
            out.append(chr(x))
    return "".join(out)


def load_table(path: str) -> Table:
    with open(path, "rb") as f:
        raw = f.read()
    series = os.path.basename(path)[:3].upper()
    t = Table(path=path, series=series)

    # file checksum: XOR of all bytes before the final "C xx" line
    pos = raw.rfind(b"\nC ")
    if pos >= 0:
        try:
            t.checksum_stored = int(raw[pos + 3: pos + 5], 16)
        except ValueError:
            t.checksum_stored = None
        t.checksum_calc = _xor(raw[: pos + 1])
        if not t.checksum_ok:
            t.warnings.append(
                f"file checksum mismatch: stored {t.checksum_stored}, computed {t.checksum_calc:02X}")
    else:
        t.warnings.append("no checksum line")

    section = ""
    for lineno, bline in enumerate(raw.split(b"\n"), 1):
        line = decode_line(bline).rstrip()
        if not line:
            continue
        c = line[0]
        if c == ";":
            if line.startswith(";Stand"):
                t.header.append(line[1:].strip())
            continue
        if len(line) > 1 and line[1] == " " and c in "BICUVG":
            if c == "B":
                section = line[2:].split()[0].upper() if line[2:].split() else ""
            elif c == "I":
                t.index = line[2:].strip()
            elif c == "U":
                t.updated = line[2:].strip()
            elif c == "V":
                t.name = line[2:].strip()
            elif c == "G":
                m = _G_RE.match(line)
                if m:
                    gm, sa, vn, flag, rest = m.groups()
                    asw, comment = _split_rest(rest)
                    t.gvn_current = Row(ZUSATZ, "G", "GVN", "", "", gm.upper(), sa.upper(),
                                        vn.upper(), flag, asw, comment, lineno)
            continue
        m = _ROW_RE.match(line)
        if not m:
            t.warnings.append(f"line {lineno}: unparsed: {line[:60]}")
            continue
        kind, key, sw, date, gm, sa, vn, flag, rest = m.groups()
        asw, comment = _split_rest(rest)
        row = Row(section, kind or "", key, sw or "", date or "", gm.upper(), sa.upper(),
                  vn.upper(), flag.upper(), asw, comment, lineno, index=len(t.rows))
        t.rows.append(row)
    return t


def _split_rest(rest: str) -> tuple[list[str], str]:
    if "//" in rest:
        a, c = rest.split("//", 1)
    else:
        a, c = rest, ""
    return a.split(), c.strip()


def default_data_dir() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "Data")


def list_tables(data_dir: str | None = None) -> dict[str, str]:
    d = data_dir or default_data_dir()
    out = {}
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.upper().endswith("ZST.000"):
                out[f[:3].upper()] = os.path.join(d, f)
    return out


_cache: dict[str, Table] = {}


def get_table(series: str, data_dir: str | None = None) -> Table:
    tables = list_tables(data_dir)
    series = series.upper()
    if series not in tables:
        raise KeyError(f"no table for series {series} (have: {', '.join(tables)})")
    path = tables[series]
    if path not in _cache:
        _cache[path] = load_table(path)
    return _cache[path]
