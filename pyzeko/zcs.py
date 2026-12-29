"""ZCS keys and their check characters (exe 0x96b0)."""

from __future__ import annotations

import re
from dataclasses import dataclass

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
LENGTHS = {"C1": 8, "C2": 16, "C3": 10}
NAMES = {"C1": "GM", "C2": "SA", "C3": "VN"}


def chk(s: str) -> str:
    """Check char: digits 0-9, letters A-Z = 10-35, weights 3,1,3,1..., sum mod 36."""
    total = 0
    for i, ch in enumerate(s.upper()):
        v = ALPHABET.find(ch)
        if v < 0:
            raise ValueError(f"invalid character {ch!r}")
        total += v * (3 if i % 2 == 0 else 1)
    return ALPHABET[total % 36]


def key_check(which: str, hexval: str) -> str:
    return chk(which + hexval)


def vin_check(vin17: str) -> str:
    return chk("FP" + vin17)


@dataclass(frozen=True)
class ZCS:
    gm: str  # 8 hex
    sa: str  # 16 hex
    vn: str  # 10 hex

    @property
    def c1(self) -> str:
        return key_check("C1", self.gm)

    @property
    def c2(self) -> str:
        return key_check("C2", self.sa)

    @property
    def c3(self) -> str:
        return key_check("C3", self.vn)

    def formatted(self) -> tuple[str, str, str]:
        return (f"{self.gm}-{self.c1}", f"{self.sa}-{self.c2}", f"{self.vn}-{self.c3}")

    def __str__(self) -> str:
        a, b, c = self.formatted()
        return f"GM {a}  SA {b}  VN {c}"

    @property
    def sa_int(self) -> int:
        return int(self.sa, 16)

    @property
    def vn_int(self) -> int:
        return int(self.vn, 16)


@dataclass
class ParsedKey:
    which: str
    hex: str
    check: str | None      # as entered, None if not given
    expected: str

    @property
    def ok(self) -> bool:
        return self.check is None or self.check == self.expected

    @property
    def given(self) -> bool:
        return self.check is not None


def parse_key(which: str, text: str) -> ParsedKey:
    """Accept '53410000-W', '53410000W', '53410000 W', 'C1 53410000 W', lowercase."""
    n = LENGTHS[which]
    s = re.sub(r"[\s\-_:/]", "", text.upper())
    for prefix in (which, NAMES[which]):
        if s.startswith(prefix) and len(s) > n:
            s = s[len(prefix):]
            break
    if len(s) not in (n, n + 1):
        raise ValueError(f"{NAMES[which]} key must be {n} hex digits (+ optional check char)")
    h = s[:n]
    if not re.fullmatch(r"[0-9A-F]+", h):
        raise ValueError(f"{NAMES[which]} key must be hexadecimal")
    c = s[n] if len(s) == n + 1 else None
    return ParsedKey(which, h, c, key_check(which, h))


def parse_vin(text: str) -> tuple[str, str | None]:
    """Return (VIN17, check char or None). Accepts 'WBA...17' with optional 18th char."""
    s = re.sub(r"[\s\-]", "", text.upper())
    if len(s) not in (17, 18) or not re.fullmatch(r"[0-9A-Z]+", s):
        raise ValueError("VIN must be 17 characters (+ optional check char)")
    return s[:17], (s[17] if len(s) == 18 else None)
