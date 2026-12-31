"""English/German text for table descriptions and option keywords.

The ZST tables are written in German (with some English in later series).
English is the default display language; German keeps the original text.

* ``desc(row)``      - a row's description in the current language
* ``asw_info(kw)``   - English name and explanation of an option keyword
* ``set_language`` / ``get_language``
"""
from __future__ import annotations

import glob
import json
import os

from .types import translate_type

_HERE = os.path.dirname(__file__)
LANGUAGES = ("en", "de")

_lang = "en"
_desc_en: dict[str, str] | None = None
_asw_en: dict[str, dict] | None = None


def set_language(lang: str) -> None:
    global _lang
    lang = (lang or "en").lower()[:2]
    if lang not in LANGUAGES:
        raise ValueError(f"unsupported language {lang!r}; use one of {LANGUAGES}")
    _lang = lang


def get_language() -> str:
    return _lang


def _descriptions() -> dict[str, str]:
    global _desc_en
    if _desc_en is None:
        d: dict[str, str] = {}
        for path in sorted(glob.glob(os.path.join(_HERE, "desc_en_*.json"))):
            with open(path, encoding="utf-8") as fh:
                d.update(json.load(fh))
        _desc_en = d
    return _desc_en


def _asw() -> dict[str, dict]:
    global _asw_en
    if _asw_en is None:
        with open(os.path.join(_HERE, "asw_en.json"), encoding="utf-8") as fh:
            _asw_en = json.load(fh)
    return _asw_en


def translate(text: str, is_type: bool = False) -> str:
    """English for a German table description (falls back to the original)."""
    if not text:
        return text
    if is_type:
        return translate_type(text)
    return _descriptions().get(text, text)


def has_translation(text: str) -> bool:
    return text in _descriptions()


def desc(row, lang: str | None = None) -> str:
    """Description of a table row in ``lang`` (default: current language)."""
    text = row.description
    if (lang or _lang) == "de":
        return text
    return translate(text, is_type=row.section == "TYP")


def asw_info(keyword: str) -> dict | None:
    """``{"name": ..., "info": ...}`` for an option keyword, or None."""
    return _asw().get(keyword)


def asw_name(keyword: str) -> str:
    info = asw_info(keyword)
    return info["name"] if info else keyword


def asw_keywords() -> set[str]:
    return set(_asw())
