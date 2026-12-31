# pyzeko – ZEKO 4.2a in Python/PyQt5

Re-implementation of BMW's DOS tool ZEKO (coding key determination / interpretation)
using the original tables in `Data/*ZST.000` (E31, E32, E34, E36, E38, E39, E46, E52, E53, R50).
The original `Zeko_4.2a.exe` and tables are left untouched.

## Use

```sh
python3 -m pyzeko                       # GUI
python3 -m pyzeko decode 53410000-W 00000A000C00C4C0-S 0000002445-U --series E39 [--vin WBA...] [--bits]
python3 -m pyzeko --lang de decode ...   # original German table texts
python3 -m pyzeko encode --series E39 --date 1996-02 --type DD41 \
        --sa 302,411,534,540,555,877 --sup MA96,LCM5,IHK2 [--vin WBA...] [--pdf codes.pdf]
python3 -m pyzeko check C1 53410000     # check char (C1/C2/C3/FP)
python3 -m pyzeko series                # list tables
python3 -m unittest discover -s tests   # tests (set QT_QPA_PLATFORM=offscreen for the GUI test)
```

Needs Python 3.10+ and PyQt5 (GUI, PDF/print only; encode/decode work without it):
`pip install -r requirements.txt`. PyQt5 is kept below 5.15.12, because 5.15.12 and 5.15.13
crash as soon as a window opens under X11.

## AppImage and CI

`packaging/build_appimage.sh` builds a self-contained `pyzeko-<version>-x86_64.AppImage`
(PyInstaller + appimagetool; the tables and translations are bundled). It needs Python 3.11+
with `PyQt5` and `pyinstaller` installed (set `PYTHON=` to choose the interpreter) and `curl`.
The AppImage opens the GUI with no arguments and works as the CLI otherwise:

```sh
./pyzeko-0.1.0-x86_64.AppImage                       # GUI
./pyzeko-0.1.0-x86_64.AppImage decode 53410000-W 00000A000C00C4C0-S 0000002445-U
```

GitHub Actions (`.github/workflows/ci.yml`) runs on every push and pull request:

1. **lint**: `ruff check .` (settings in `pyproject.toml`);
2. **test**: the unittest suite on Python 3.10 and 3.12 with offscreen Qt;
3. **appimage**: builds and smoke-tests the AppImage and uploads it as the `pyzeko-appimage`
   workflow artifact. Pushing a tag like `v0.1.0` also attaches it to a GitHub Release.
   Bump `version` in `pyproject.toml` before tagging.

## English translation and extra descriptions

Table texts are shown in **English** by default. In the GUI, use *Language → Deutsch*
to see the original German table texts; the choice is remembered. In English mode the
German original is in each row's tooltip. On the command line, use `--lang de`.

* **Option and supplement descriptions**: all 2,625 different texts in the 10 tables
  were translated by hand (`pyzeko/i18n/desc_en_*.json`, German → English).
* **Type descriptions** ("523iA TÜ Limousine LL") are translated by rules
  (`pyzeko/i18n/types.py`): Limousine→Sedan, TÜ→facelift, LL/RL→LHD/RHD, countries, etc.
  `type_overrides_en.json` fixes the few cases the rules get wrong.
* **Option keywords** (ASW, e.g. `DWA`, `LWR_MAN`, `MAERZ96`): `pyzeko/i18n/asw_en.json`
  gives a short name and explanation for all 370 of them. In the GUI they appear as
  tooltips on the keyword cells; reports end with a glossary of the keywords used.
* **Type details** (`pyzeko/typeinfo.py`) decode the type row's keywords:
  - model, body, gearbox, steering side, market;
  - engine, e.g. `M52B25` → M52, petrol, 2.5 l. `S` engines are M engines, `D` means diesel.
* **Bit map**: Interpret → *Bit map* tab, or `decode --bits`. Each set SA/VN bit is
  listed with:
  - the keyword(s) it stands for;
  - its meaning;
  - its source: type, GVN, SA/LA code, supplement, or *unexplained*.

  How keywords are matched to bits:
  - A bit's keywords are those of the row that sets it.
  - If that row has several keywords, the one whose rows all share the bit wins,
    counting only rows valid at the inferred date (ZEKO reuses VN bits over the years).
  - For unexplained SA bits, the keyword is a guess, marked "probably" / "(?)".

## How ZEKO works (reverse-engineered from the exe)

* **Check characters**: digits 0-9 and letters A-Z count as 0-35. Weights are 3,1,3,1,…,
  and the check is the sum mod 36. The string checked is `C1`+GM, `C2`+SA, `C3`+VN, or
  `FP`+VIN17.
* **Table checksum**: the `C xx` line is the XOR of all bytes before it.
* **Date switch**: `N MMYY` = valid from that month, `V MMYY` = valid before it. Years 50-99 are
  19xx, 00-49 are 20xx. Of the valid rows for one key, the one nearest the production date wins;
  undated rows have the lowest priority. Flag `S` rows are never used, and flag `0` rows are
  accepted but add no bits.
* **Determination** combines these in order:
  1. the single valid `GVN` row,
  2. the type row,
  3. each SA/LA row,
  4. the selected supplements (ZUSATZ rows; all-zero rows are hidden).

  GM digits 1-6 are overwritten by non-zero digits, digit 7 is OR-ed, and digit 8 is OR-ed as
  ASCII. SA and VN are OR-ed.
* **Interpretation** is pyzeko's own addition. It finds the type from the GM, tries every
  date window of the table, and explains the remaining bits with SA/LA rows first and
  supplements second. It reports the date window that leaves the fewest bits unexplained.
