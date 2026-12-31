"""ZCS determination (encode) and interpretation (decode)."""

from __future__ import annotations

from dataclasses import dataclass, field

from .zcs import ZCS
from .zst import SALA, TYP, ZUSATZ, Resolved, Row, Table, fmt_zdate, zdate, zdate_to_ym

HEX = "0123456789ABCDEF"


class ZekoError(Exception):
    pass


# ----------------------------------------------------------------------------
# bit merging (exe 0xac1e / 0xa27e)

def _nib_or(a: str, b: str) -> str:
    return HEX[int(a, 16) | int(b, 16)]


def merge_row(gm: list[str], sa: list[str], vn: list[str], row: Row) -> None:
    """Merge one table row into the key buffers exactly like ZEKO does.

    GM digits 1-6 are overwritten by non-zero row digits, digit 7 is OR-ed as a
    nibble, digit 8 is OR-ed as an ASCII character. SA and VN are OR-ed nibble
    by nibble. Rows with flag '0' contribute nothing.
    """
    if row.flag == "0":
        return
    for i in range(6):
        if row.gm[i] != "0":
            gm[i] = row.gm[i]
    gm[6] = _nib_or(gm[6], row.gm[6])
    if row.gm[7] != "0":
        c = chr(ord(gm[7]) | ord(row.gm[7]))
        gm[7] = c if c in HEX else row.gm[7]
    for i in range(16):
        sa[i] = _nib_or(sa[i], row.sa[i])
    for i in range(10):
        vn[i] = _nib_or(vn[i], row.vn[i])


@dataclass
class Contribution:
    role: str   # 'GVN', 'Type', 'SA/LA', 'Supplement'
    row: Row


@dataclass
class Determination:
    zcs: ZCS
    prod: int
    type_row: Row
    trace: list[Contribution]
    warnings: list[str] = field(default_factory=list)


def _norm_sa(code: str) -> str:
    code = code.strip().upper()
    return code.zfill(4) if code.isdigit() and len(code) < 4 else code


def determine(table: Table, year: int, month: int, type_key: str,
              sala_keys: list[str] | tuple = (), supplement_keys: list[str] | tuple = (),
              strict: bool = False) -> Determination:
    prod = zdate(year, month)
    res = table.resolve(prod)
    gm, sa, vn = list("0" * 8), list("0" * 16), list("0" * 10)
    trace: list[Contribution] = []
    warnings: list[str] = []

    gvn = res.gvn()
    if gvn is not None:
        merge_row(gm, sa, vn, gvn)
        trace.append(Contribution("GVN", gvn))
    else:
        warnings.append("no basic version (GVN) valid for this date")

    type_key = type_key.strip().upper()
    types = res.find(TYP, type_key)
    if not types:
        if any(r.key == type_key for r in table.section(TYP)):
            raise ZekoError(f"type {type_key} is not valid for {fmt_zdate(prod)}")
        raise ZekoError(f"unknown type {type_key}")
    if len(types) > 1:
        raise ZekoError(f"second line with valid type {type_key} found")
    merge_row(gm, sa, vn, types[0])
    trace.append(Contribution("Type", types[0]))

    seen = set()
    for code in sala_keys:
        code = _norm_sa(code)
        if not code or code in seen:
            continue
        seen.add(code)
        rows = res.find(SALA, code)
        if not rows:
            known = [r for r in table.section(SALA) if r.key == code]
            if not known:
                msg = f"SA/LA {code} not in table (ignored)"
            elif all(r.flag == "S" for r in known):
                msg = f"SA/LA {code} is disabled (S) in table (ignored)"
            else:
                msg = f"SA/LA {code} not valid for {fmt_zdate(prod)} (ignored)"
            if strict:
                raise ZekoError(msg.replace(" (ignored)", ""))
            warnings.append(msg)
            continue
        if len(rows) > 1:
            raise ZekoError(f"second line with valid SA/LA {code} found")
        merge_row(gm, sa, vn, rows[0])
        trace.append(Contribution("SA/LA", rows[0]))

    wanted = {k.strip().upper() for k in supplement_keys if k.strip()}
    matched = set()
    for r in res.rows:
        if r.section != ZUSATZ or r.is_gvn:
            continue
        auto = r.kind == "H" and r.key.startswith("GE")   # exe 0xb2a1
        if r.key in wanted or auto:
            matched.add(r.key)
            merge_row(gm, sa, vn, r)
            trace.append(Contribution("Supplement", r))
    for k in sorted(wanted - matched):
        msg = f"supplement {k} not valid for {fmt_zdate(prod)} (ignored)"
        if strict:
            raise ZekoError(msg.replace(" (ignored)", ""))
        warnings.append(msg)

    return Determination(ZCS("".join(gm), "".join(sa), "".join(vn)), prod, types[0], trace, warnings)


# ----------------------------------------------------------------------------
# interpretation

@dataclass
class Match:
    role: str          # 'SA/LA' or 'Supplement'
    row: Row
    new_sa: int        # SA bits this row explains beyond the base
    new_vn: int
    gm_part: bool = False


@dataclass
class Interpretation:
    zcs: ZCS
    type_row: Row | None
    type_candidates: list[str]
    gvn: Row | None
    date_from: int | None
    date_to: int | None        # exclusive upper bound, None = open
    matches: list[Match]
    implied: list[Row]         # valid rows whose bits are all already covered
    unexplained_sa: int
    unexplained_vn: int
    unexplained_gm: str
    notes: list[str] = field(default_factory=list)

    @property
    def score(self) -> int:
        return bin(self.unexplained_sa).count("1") + bin(self.unexplained_vn).count("1") \
            + sum(1 for c in self.unexplained_gm if c != "0")

    @property
    def rank(self) -> tuple[int, int]:
        """Lower is better: unexplained bits first, then supplements needed."""
        return (self.score, sum(1 for m in self.matches if m.role == "Supplement"))

    def date_range_label(self) -> str:
        if self.date_from is None:
            return "unknown"
        a = fmt_zdate(self.date_from)
        if self.date_to is None:
            return f"{a} or later"
        return f"{a} – before {fmt_zdate(self.date_to)}"


def _gm_covers(gm: str, row_gm: str) -> bool:
    """Could this row's GM contribution be part of gm?"""
    for i in range(6):
        if row_gm[i] != "0" and row_gm[i] != gm[i]:
            return False
    for i in (6, 7):
        r, g = int(row_gm[i], 16), int(gm[i], 16)
        if r & ~g:
            return False
    return True


def _gm_residual(gm: str, base_gm: str) -> str:
    out = []
    for i in range(8):
        g, b = gm[i], base_gm[i]
        if i < 6:
            out.append("0" if g == b else g)
        else:
            out.append(HEX[int(g, 16) & ~int(b, 16)])
    return "".join(out)


def _sample_dates(table: Table) -> list[tuple[int, int | None]]:
    """Intervals [start, end) over which the set of valid rows is constant."""
    b = table.boundaries()
    if not b:
        return [(zdate(1990, 1), None)]
    y, m = zdate_to_ym(b[0])
    y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    pts = [zdate(y, m)] + b
    out = []
    for i, p in enumerate(pts):
        out.append((p, pts[i + 1] if i + 1 < len(pts) else None))
    return out


def interpret(table: Table, zcs: ZCS) -> Interpretation:
    gm = zcs.gm
    sa_v, vn_v = zcs.sa_int, zcs.vn_int
    type_keys = []
    for r in table.section(TYP):
        if r.gm[:4] == gm[:4] and r.key not in type_keys:
            type_keys.append(r.key)

    best: Interpretation | None = None
    for start, end in _sample_dates(table):
        res = table.resolve(start)
        for tk in type_keys or [None]:
            cand = _interpret_at(table, res, zcs, tk, start, end)
            if cand is None:
                continue
            if best is None or cand.rank < best.rank:
                best = cand
            elif cand.rank == best.rank and _same(best, cand) \
                    and best.date_to == cand.date_from:
                best.date_to = cand.date_to   # extend contiguous window
    if best is None:
        return Interpretation(zcs, None, type_keys, None, None, None, [], [],
                              sa_v, vn_v, gm,
                              ["no type with this GM key is valid at any date" if type_keys
                               else "GM key matches no type of this series"])
    best.type_candidates = type_keys
    return best


def _same(a: Interpretation, b: Interpretation) -> bool:
    return (a.type_row is not None and b.type_row is not None
            and a.type_row.key == b.type_row.key
            and [m.row.key for m in a.matches] == [m.row.key for m in b.matches])


def _interpret_at(table: Table, res: Resolved, zcs: ZCS, type_key: str | None,
                  start: int, end: int | None) -> Interpretation | None:
    gm = zcs.gm
    sa_v, vn_v = zcs.sa_int, zcs.vn_int
    base_gm, base_sa, base_vn = list("0" * 8), list("0" * 16), list("0" * 10)
    gvn = res.gvn()
    if gvn is not None:
        if gvn.sa_int & ~sa_v or gvn.vn_int & ~vn_v:
            return None
        merge_row(base_gm, base_sa, base_vn, gvn)
    type_row = None
    if type_key:
        rows = res.find(TYP, type_key)
        if len(rows) != 1:
            return None
        type_row = rows[0]
        if type_row.flag != "0" and (type_row.sa_int & ~sa_v or type_row.vn_int & ~vn_v
                                     or not _gm_covers(gm, type_row.gm)):
            return None
        merge_row(base_gm, base_sa, base_vn, type_row)
    b_sa, b_vn = int("".join(base_sa), 16), int("".join(base_vn), 16)
    r_sa, r_vn = sa_v & ~b_sa, vn_v & ~b_vn
    r_gm = _gm_residual(gm, "".join(base_gm))

    matches, implied = [], []
    cov_sa = cov_vn = 0
    gm_left = list(r_gm)
    # SA/LA rows explain bits first; supplements only explain what is left.
    ordered = [r for r in res.rows if r.section == SALA] + \
              [r for r in res.rows if r.section == ZUSATZ]
    for r in ordered:
        if r.is_gvn or r.flag == "0" or r.is_zero:
            continue
        if r.sa_int & ~sa_v or r.vn_int & ~vn_v or not _gm_covers(gm, r.gm):
            continue
        role = "SA/LA" if r.section == SALA else "Supplement"
        if role == "SA/LA":
            ns, nv = r.sa_int & r_sa, r.vn_int & r_vn
            gm_hit = any(r.gm[i] != "0" and r_gm[i] != "0" for i in range(8))
        else:
            ns, nv = r.sa_int & r_sa & ~cov_sa, r.vn_int & r_vn & ~cov_vn
            gm_hit = any(r.gm[i] != "0" and gm_left[i] != "0" for i in range(8))
        if ns or nv or gm_hit:
            matches.append(Match(role, r, ns, nv, gm_hit))
            cov_sa |= ns
            cov_vn |= nv
            if gm_hit:
                for i in range(8):
                    if r.gm[i] != "0":
                        gm_left[i] = "0" if i < 6 else HEX[int(gm_left[i], 16) & ~int(r.gm[i], 16)]
        else:
            implied.append(r)
    return Interpretation(zcs, type_row, [], gvn, start, end, matches, implied,
                          r_sa & ~cov_sa, r_vn & ~cov_vn, "".join(gm_left))


# ----------------------------------------------------------------------------
# bit-level map

@dataclass
class BitInfo:
    key: str                 # 'SA' or 'VN'
    bit: int
    mask: str                # hex mask, full key width
    keywords: list[str]      # ASW keywords that stand for this bit
    source: str              # 'Type', 'GVN', 'SA/LA', 'Supplement' or 'Unexplained'
    rows: list[Row] = field(default_factory=list)   # rows that set it
    hint: bool = False       # keywords guessed from other dates (bit unexplained)

    @property
    def explained(self) -> bool:
        return self.source != "Unexplained"


def _and_masks(rows) -> dict[str, tuple[int, int]]:
    masks: dict[str, list[int]] = {}
    for r in rows:
        if r.section == TYP or r.flag != "1" or r.is_zero or not r.asw:
            continue
        for kw in r.asw:
            m = masks.get(kw)
            if m is None:
                masks[kw] = [r.sa_int, r.vn_int]
            else:
                m[0] &= r.sa_int
                m[1] &= r.vn_int
    return {k: (v[0], v[1]) for k, v in masks.items()}


def _pick(masks: dict[str, tuple[int, int]], key: str, bit: int,
          among: list[str] | None = None) -> list[str]:
    """Keywords whose AND mask holds the bit, the most specific (fewest bits) first."""
    idx = 0 if key == "SA" else 1
    best, size = [], None
    for kw in (among if among is not None else sorted(masks)):
        m = masks.get(kw)
        if m is None or not m[idx] >> bit & 1:
            continue
        n = bin(m[0]).count("1") + bin(m[1]).count("1")
        if size is None or n < size:
            best, size = [kw], n
        elif n == size:
            best.append(kw)
    return best


_mask_cache: dict[tuple[int, int | None], dict[str, tuple[int, int]]] = {}


def _masks_for(table: Table, prod: int | None) -> dict[str, tuple[int, int]]:
    """AND masks over the rows valid at ``prod`` (all rows when None).

    For each keyword, the bits common to every row that carries it are what
    the keyword itself sets. Restricting to one date matters because ZEKO
    recycles VN bits: the same bit means different things in different years.
    """
    ck = (id(table), prod)
    if ck not in _mask_cache:
        rows = table.rows if prod is None else table.resolve(prod).rows
        _mask_cache[ck] = _and_masks(rows)
    return _mask_cache[ck]


def bit_map(table: Table, zcs: ZCS, it: Interpretation | None = None) -> list[BitInfo]:
    """Every set SA/VN bit of ``zcs`` with its keyword(s) and where it comes from."""
    if it is None:
        it = interpret(table, zcs)
    at_date = _masks_for(table, it.date_from) if it.date_from is not None else {}
    out: list[BitInfo] = []
    for key, value, width, attr in (("SA", zcs.sa_int, 16, "sa_int"),
                                    ("VN", zcs.vn_int, 10, "vn_int")):
        for b in bits(value, width):
            m = 1 << b
            rows: list[Row] = []
            source = "Unexplained"
            if it.gvn is not None and getattr(it.gvn, attr) & m:
                source, rows = "GVN", [it.gvn]
            elif it.type_row is not None and getattr(it.type_row, attr) & m:
                source, rows = "Type", [it.type_row]
            else:
                hits = [x for x in it.matches if getattr(x.row, attr) & m]
                if hits:
                    source = hits[0].role
                    rows = [x.row for x in hits]
            def self_hint(key=key, b=b) -> list[str]:
                # VN bits are recycled over the years, so only same-date rows
                # are trusted for them; SA bits are stable enough to look wider.
                found = _pick(at_date, key, b)
                if not found and key == "SA":
                    found = _pick(_masks_for(table, None), key, b)
                return found

            hint = False
            if rows:
                cand: list[str] = []
                for r in rows:
                    if r.section != TYP:
                        cand += [k for k in r.asw if k not in cand]
                kws = cand if len(cand) <= 1 else (_pick(at_date, key, b, cand) or cand)
                if not kws and key == "SA":
                    kws = self_hint()
                    hint = bool(kws)
            else:
                kws = self_hint()
                hint = bool(kws)
            out.append(BitInfo(key, b, bit_hex(b, width), kws, source, rows, hint))
    return out


def bits(value: int, width: int) -> list[int]:
    return [b for b in range(width * 4) if value >> b & 1]


def bit_hex(bit: int, width: int) -> str:
    return f"{1 << bit:0{width}X}"
