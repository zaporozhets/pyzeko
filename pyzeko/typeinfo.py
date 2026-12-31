"""Decode a vehicle-type row into plain-English facts.

Type rows carry their facts as ASW keywords, e.g. DD41:
``LIM M52B25 AUT LL`` -> sedan, M52 2.5 l petrol, automatic, left-hand drive.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import i18n
from .zst import Row

ENGINE_RE = re.compile(r"^([MNSW])(\d{2})([BD])(\d{2})(.*)$")

BODY = {
    "LIM": "Sedan", "TOUR": "Touring (estate)", "COUP": "Coupé",
    "CABR": "Convertible", "COMP": "Compact (hatchback)",
    "ROA3": "Roadster (Z3)", "ROA5": "Roadster / coupé (Z3, E36/8)",
    "KURZ": "Sedan, normal wheelbase", "LANG": "Sedan, long wheelbase (L)",
    "XLANG": "Sedan, extra-long wheelbase (XL, Protection)",
}
GEARBOX = {
    "MAN": "Manual", "AUT": "Automatic",
    "AUT_4_GANG": "4-speed automatic", "AUT_GM5": "5-speed automatic (GM5)",
}
STEERING = {"LL": "Left-hand drive (LHD)", "RL": "Right-hand drive (RHD)"}
MARKET = {
    "BASIS": "Base / ECE (Europe and rest of world)", "US": "USA",
    "CKD": "CKD (assembled locally from kits)", "INDIEN": "India",
    "INDONESIEN": "Indonesia", "MALAYSIA": "Malaysia", "MEXICO": "Mexico",
    "PHILIPPINEN": "Philippines", "THAILAND": "Thailand", "VIETNAM": "Vietnam",
    "AEGYPTEN": "Egypt", "ZA": "South Africa", "JAPAN": "Japan",
}
EXTRAS = {
    "TU": "Facelift (technical update)", "CNG": "Natural-gas (CNG) engine",
    "PROTECTION": "Protection (armoured) vehicle",
    "SICH_US": "US security vehicle", "SIA_DIESEL_KURZ": "Short diesel service interval",
    "TACHO_300_KM/H": "300 km/h speedometer", "EWS_CAN": "EWS immobiliser on CAN",
    "AMP": "Amplifier", "X5ALPINA": "Alpina X5 4.6",
    "MINI_ONE": "MINI One", "MINI_14": "MINI One 1.4", "MINI_PACIFIC": "MINI (Pacific markets)",
    "COOPER": "MINI Cooper", "COOPER_S": "MINI Cooper S",
}
ENGINE_FAMILY = {"M": "BMW", "N": "BMW (new generation)", "S": "BMW M", "W": "MINI (Tritec)"}


@dataclass
class EngineInfo:
    code: str
    family: str
    fuel: str
    litres: float
    suffix: str = ""

    def label(self) -> str:
        s = f"{self.code[:3]}, {self.fuel}, {self.litres:.1f} l"
        if self.family.startswith("BMW M"):
            s += " (M engine)"
        if self.suffix:
            s += f", variant {self.suffix}"
        return s


@dataclass
class TypeInfo:
    key: str
    model: str = ""
    body: str = ""
    engine: EngineInfo | None = None
    power_kw: int | None = None
    gearbox: str = ""
    steering: str = ""
    market: list[str] = field(default_factory=list)
    extras: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    gm_type: str = ""
    gm_country: str = ""

    def lines(self) -> list[tuple[str, str]]:
        out = [("Type key", self.key)]
        if self.model:
            out.append(("Model", self.model))
        if self.body:
            out.append(("Body", self.body))
        if self.engine:
            eng = self.engine.label()
            if self.power_kw:
                eng += f", {self.power_kw} kW"
            out.append(("Engine", f"{self.engine.code} ({eng})"))
        if self.gearbox:
            out.append(("Gearbox", self.gearbox))
        if self.steering:
            out.append(("Steering", self.steering))
        if self.market:
            out.append(("Market", ", ".join(self.market)))
        if self.extras:
            out.append(("Extras", ", ".join(self.extras)))
        if self.unknown:
            out.append(("Other keywords", " ".join(self.unknown)))
        if self.gm_type:
            out.append(("GM key", f"type part {self.gm_type}, country/LA part {self.gm_country}"))
        return out

    def summary(self) -> str:
        parts = [p for p in (self.model, self.body,
                             self.engine.label() if self.engine else "",
                             self.gearbox, self.steering) if p]
        return " · ".join(parts)


def decode_engine(code: str) -> EngineInfo | None:
    m = ENGINE_RE.match(code)
    if not m:
        return None
    prefix, _num, fuel, disp, suffix = m.groups()
    return EngineInfo(code=code, family=ENGINE_FAMILY.get(prefix, prefix),
                      fuel="diesel" if fuel == "D" else "petrol",
                      litres=int(disp) / 10, suffix=suffix)




def _model_from(desc: str) -> str:
    m = re.search(r"\b(?:\d{3}[a-zA-Z]*|M[35]|X5|Z[358])\b", desc)
    return m.group(0) if m else ""


def decode_type(row: Row) -> TypeInfo:
    info = TypeInfo(key=row.key, model=_model_from(row.description))
    for tok in row.asw:
        if tok in BODY:
            info.body = BODY[tok]
        elif tok in GEARBOX:
            info.gearbox = GEARBOX[tok] if not info.gearbox or tok.startswith("AUT_") else info.gearbox
        elif tok in STEERING:
            info.steering = STEERING[tok]
        elif tok in MARKET:
            info.market.append(MARKET[tok])
        elif tok in EXTRAS:
            info.extras.append(EXTRAS[tok])
        elif tok.startswith("KW_") and tok[3:].isdigit():
            info.power_kw = int(tok[3:])
        elif (eng := decode_engine(tok)) is not None:
            info.engine = eng
        elif i18n.asw_info(tok):
            info.extras.append(i18n.asw_name(tok))
        else:
            info.unknown.append(tok)
    if row.gm and len(row.gm) == 8:
        info.gm_type, info.gm_country = row.gm[:4], row.gm[4:]
    if info.engine is None:
        for word in row.description.split():
            if (eng := decode_engine(word)) is not None:
                info.engine = eng
                break
    if not info.model:
        mini = [e for e in info.extras if e.startswith("MINI")]
        info.model = mini[0] if mini else ""
    if not info.body and row.description:
        low = row.description.lower()
        for word, body in (("limousine", "Sedan"), ("touring", "Touring (estate)"),
                           ("coup", "Coupé"), ("cabrio", "Convertible"),
                           ("compact", "Compact (hatchback)"), ("roadster", "Roadster"),
                           ("x5", "SAV (X5)"), ("mini", "Hatchback (MINI)"),
                           ("cooper", "Hatchback (MINI)")):
            if word in low:
                info.body = body
                break
    return info
