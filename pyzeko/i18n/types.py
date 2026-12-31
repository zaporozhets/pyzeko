"""Rule-based English rendering of vehicle-type descriptions.

Type descriptions are formulaic ("523iA TÜ Limousine LL (09/98)"), so a small
phrase table translates them more consistently than per-string entries.
Strings the rules get wrong are fixed in type_overrides_en.json.
"""
from __future__ import annotations

import json
import os
import re

_HERE = os.path.dirname(__file__)

# Multi-word phrases first; applied in order, case-sensitive, on word boundaries.
_PHRASES: list[tuple[str, str]] = [
    (r"ACHTUNG:?\s*(.*?)\s*wählen", r"NOTE: select \1"),
    (r"ACHTUNG:?", "NOTE:"),
    (r"Exp\.\s*n\.", "export to"),
    (r"in dtsch\.? Werk gefertigt", "built in a German plant"),
    (r"nicht mehr Serie", "no longer standard"),
    (r"nicht mehr", "no longer"),
    (r"nie produziert", "never produced"),
    (r"nie produktiv", "never in production"),
    (r"in Verbindung mit", "in combination with"),
    (r"in Deutschl(?:and|\.)? gef(?:ertigt|\.)", "built in Germany"),
    (r"leist\.\s*gest\.", "uprated"),
    (r"Sicherheitsfzg\.?", "security vehicle"),
    (r"Sicherheitsfahrzeug", "security vehicle"),
    (r"Basisschlüssel", "base key"),
    (r"Regenlichtsensor", "rain/light sensor"),
    (r"Fondairbag", "rear airbag"),
    (r"Nebelsch\.?", "fog lamps"),
    (r"Leichtpanzer", "light armour"),
    (r"Handschalter", "manual gearbox"),
    (r"Zusteuerung", "automatic addition"),
    (r"Ersatzweise", "as a replacement"),
    (r"gefertigt", "built"),
    (r"Lateinamerika", "Latin America"),
    (r"Lim\.Aut\.RL", "Sedan auto RHD"),
    (r"Lim\.Aut\.", "Sedan auto"),
    (r"Lim\.RL", "Sedan RHD"),
    (r"Limousine", "Sedan"),
    (r"Lim\.?", "Sedan"),
    (r"Tour", "Touring"),
    (r"Cabrio", "Convertible"),
    (r"CABRIO", "CONVERTIBLE"),
    (r"Coupe", "Coupé"),
    (r"T[ÜU]E?", "facelift"),
    (r"Behörde", "authorities"),
    (r"Anlauf", "launch"),
    (r"Einsatz", "introduced"),
    (r"Serie", "standard"),
    (r"Typ", "type"),
    (r"Werk", "factory"),
    (r"wählen", "select"),
    (r"deakt\.?", "deactivated"),
    (r"kommt", "comes"),
    (r"alter", "old"),
    (r"hinten", "rear"),
    (r"hi", "rear"),
    (r"offen", "open"),
    (r"ohne", "without"),
    (r"mit", "with"),
    (r"nur", "only"),
    (r"nicht", "not"),
    (r"und", "and"),
    (r"u\.", "and"),
    (r"als", "as"),
    (r"vor", "before"),
    (r"bis", "to"),
    (r"ab", "from"),
    (r"f\.", "for"),
    (r"n\.", "to"),
    (r"gef\.", "built"),
    (r"dtsch\.?", "German"),
    (r"Exp\.", "export"),
    (r"Aut\.", "auto"),
    (r"aut", "auto"),
    (r"man", "manual"),
    (r"MJ", "MY"),
    # countries
    (r"Südafrika", "South Africa"),
    (r"Indonesien", "Indonesia"),
    (r"INDONESIEN", "INDONESIA"),
    (r"Indien", "India"),
    (r"Mexiko", "Mexico"),
    (r"MEXIKO", "MEXICO"),
    (r"Philipp?inen", "Philippines"),
    (r"Malaysia|Malysia", "Malaysia"),
    (r"Ägypten|Aegypten", "Egypt"),
    (r"Ru(?:ß|ss)land", "Russia"),
    (r"Griechenland", "Greece"),
    (r"Brasilien", "Brazil"),
    (r"Deutschland|Deutschl\.|Dtschl\.", "Germany"),
    (r"Kanada", "Canada"),
    (r"Australien", "Australia"),
    # steering side last, so "LL"/"RL" inside other words stay untouched
    (r"LL", "LHD"),
    (r"RL", "RHD"),
]

_COMPILED = [
    (re.compile(r"(?<![\w.])(?:" + pat + r")(?![\wÄÖÜäöüß])"), rep) for pat, rep in _PHRASES
]

_overrides: dict[str, str] | None = None


def _load_overrides() -> dict[str, str]:
    global _overrides
    if _overrides is None:
        path = os.path.join(_HERE, "type_overrides_en.json")
        try:
            with open(path, encoding="utf-8") as fh:
                _overrides = json.load(fh)
        except FileNotFoundError:
            _overrides = {}
    return _overrides


def translate_type(text: str) -> str:
    """Return an English rendering of a TYP description."""
    ov = _load_overrides()
    if text in ov:
        return ov[text]
    out = re.sub(r"\bab(?=\d)", "from ", text)
    for rx, rep in _COMPILED:
        out = rx.sub(rep, out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()
