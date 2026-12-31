"""Run with:  python3 -m unittest discover -s tests   (from the project root)."""

import os
import random
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pyzeko import i18n  # noqa: E402
from pyzeko.engine import ZekoError, bit_map, determine, interpret  # noqa: E402
from pyzeko.report import CODE39, code39_modules  # noqa: E402
from pyzeko.typeinfo import decode_type  # noqa: E402
from pyzeko.zcs import ZCS, chk, parse_key, parse_vin, vin_check  # noqa: E402
from pyzeko.zst import TYP, get_table, list_tables, load_table, zdate  # noqa: E402

# Real car read with a scanner: E39 523iA DD41 (IKE + EWS agree)
CAR_VIN = "WBADD41080BT31955"
CAR = ZCS("53410000", "00000A000C00C4C0", "0000002445")
CAR_FMT = ("53410000-W", "00000A000C00C4C0-S", "0000002445-U")
CAR_SA = ["0302", "0411", "0534", "0540", "0555", "0877"]
CAR_SUP = ["MA96", "LCM5", "IHK2"]


class Checksums(unittest.TestCase):
    def test_real_car_check_chars(self):
        self.assertEqual(CAR.formatted(), CAR_FMT)

    def test_algorithm(self):
        # weights 3,1,3,... ; 'C'=12, '1'=1
        self.assertEqual(chk("C1"), "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"[(12 * 3 + 1) % 36])
        self.assertEqual(vin_check(CAR_VIN), chk("FP" + CAR_VIN))

    def test_parse_key_forms(self):
        for text in ("53410000-W", "53410000W", "53410000 w", "C1 53410000 W", "gm53410000-w"):
            k = parse_key("C1", text)
            self.assertEqual((k.hex, k.check, k.ok), ("53410000", "W", True), text)
        self.assertIsNone(parse_key("C3", "0000002445").check)
        self.assertFalse(parse_key("C3", "0000002445-X").ok)
        with self.assertRaises(ValueError):
            parse_key("C2", "1234")
        self.assertEqual(parse_vin(CAR_VIN + vin_check(CAR_VIN))[1], vin_check(CAR_VIN))


class Tables(unittest.TestCase):
    def test_all_tables_load_with_valid_checksum(self):
        tables = list_tables()
        self.assertEqual(len(tables), 10)
        for series, path in tables.items():
            t = load_table(path)
            self.assertTrue(t.checksum_ok, series)
            self.assertEqual(t.warnings, [], series)
            self.assertGreater(len(t.rows), 100, series)

    def test_every_data_line_parsed(self):
        for series, path in list_tables().items():
            with open(path, "rb") as f:
                raw = f.read().decode("latin-1").splitlines()
            data = [ln for ln in raw if ln.strip() and ln[0] != ";"
                    and not (len(ln) > 1 and ln[1] == " " and ln[0] in "BICUVG")]
            self.assertEqual(len(data), len(load_table(path).rows), series)

    def test_date_rules(self):
        t = get_table("E39")
        # DD41: H V0995, H V0997, undated -> before 09/97 the V0997 row, after that undated
        self.assertEqual(t.resolve(zdate(1996, 2)).find("TYP", "DD41")[0].date, "0997")
        self.assertEqual(t.resolve(zdate(1997, 9)).find("TYP", "DD41")[0].date, "")
        # GVN: latest N row not after the production date
        self.assertEqual(t.resolve(zdate(1996, 2)).gvn().date, "1095")
        self.assertEqual(t.resolve(zdate(1996, 3)).gvn().date, "0396")
        self.assertEqual(t.resolve(zdate(2005, 1)).gvn().date, "0903")


class RealCar(unittest.TestCase):
    def setUp(self):
        self.t = get_table("E39")

    def test_interpret(self):
        it = interpret(self.t, CAR)
        self.assertEqual(it.type_row.key, "DD41")
        self.assertEqual(it.gvn.date, "1095")
        keys = {m.row.key for m in it.matches}
        for k in CAR_SA + CAR_SUP:
            self.assertIn(k, keys)
        # SA 510 (LWR_MAN, bit 0x80) is only codeable from 03/96, while the rest of
        # the key says 01-02/96: the car was most likely recoded later.
        self.assertEqual(it.unexplained_sa, 0x80)
        self.assertEqual(it.unexplained_vn, 0)

    def test_determine(self):
        d = determine(self.t, 1996, 2, "DD41", CAR_SA, CAR_SUP)
        self.assertEqual(d.zcs.gm, CAR.gm)
        self.assertEqual(d.zcs.vn, CAR.vn)
        self.assertEqual(d.zcs.sa_int | 0x80, CAR.sa_int)
        self.assertEqual(d.warnings, [])

    def test_errors(self):
        with self.assertRaises(ZekoError):
            determine(self.t, 1996, 2, "XX99")
        d = determine(self.t, 1996, 2, "DD41", ["9999"])
        self.assertTrue(any("9999" in w for w in d.warnings))


class RoundTrip(unittest.TestCase):
    def test_e39_types(self):
        t = get_table("E39")
        rnd = random.Random(1)
        n = 0
        for y in (1996, 1998, 2001, 2003):
            res = t.resolve(zdate(y, 6))
            # at most one country (LA 8xx) code: several would overwrite each other's GM digits
            sas = [r.key for r in res.salas() if r.flag == "1" and not r.is_zero
                   and r.gm == "00000000"]
            for tr in res.types():
                pick = rnd.sample(sas, 5)
                d = determine(t, y, 6, tr.key, pick)
                it = interpret(t, d.zcs)
                self.assertEqual(it.type_row.key, tr.key, (y, tr.key, pick))
                self.assertEqual(it.score, 0, (y, tr.key, pick))
                n += 1
        self.assertGreater(n, 200)

    def test_all_series_types_determine(self):
        for series in list_tables():
            t = get_table(series)
            for z in t.boundaries()[::10]:
                res = t.resolve(z)
                for tr in res.types()[::5]:
                    y, m = (1900 if z < 10000 else 2000) + (z // 100) % 100, z % 100
                    d = determine(t, y, m, tr.key)
                    it = interpret(t, d.zcs)
                    self.assertIsNotNone(it.type_row, (series, tr.key))


def _all_rows():
    for s in list_tables():
        for r in get_table(s).rows:
            yield s, r


class Encoding(unittest.TestCase):
    def test_no_c1_control_characters(self):
        bad = [(s, r.lineno, r.comment) for s, r in _all_rows()
               if any("\x80" <= ch <= "\x9f" for ch in r.comment)]
        self.assertEqual(bad, [])

    def test_cp850_lines_decoded(self):
        texts = {r.description for _, r in _all_rows()}
        self.assertIn("Länderausführung für Südafrika", texts)


class Translation(unittest.TestCase):
    def setUp(self):
        i18n.set_language("en")

    def test_every_description_translated(self):
        missing = sorted({r.description for _, r in _all_rows()
                          if r.section != TYP and r.description
                          and not i18n.has_translation(r.description)})
        self.assertEqual(missing, [])

    def test_every_keyword_explained(self):
        kws = {k for _, r in _all_rows() if r.section != TYP for k in r.asw}
        self.assertEqual(sorted(kws - i18n.asw_keywords()), [])
        for kw in kws:
            info = i18n.asw_info(kw)
            self.assertTrue(info["name"] and info["info"], kw)

    def test_type_descriptions_have_no_german_left(self):
        import re
        stop = re.compile(r"\b(und|mit|für|ohne|nicht|mehr|nie|nur|ab|bis|Serie|Einsatz|"
                          r"Limousine|Fzg|Sicherheitsfzg|Basisschlüssel|wählen|ACHTUNG|"
                          r"aut|man|TÜ|Südafrika|Indonesien|Indien|Mexiko|Ägypten)\b|[äöüßÄÖÜ]")
        bad = sorted({(r.description, i18n.desc(r)) for _, r in _all_rows()
                      if r.section == TYP and stop.search(i18n.desc(r))})
        self.assertEqual(bad, [])

    def test_language_switch(self):
        r = [r for r in get_table("E39").rows if r.key == "0534"][0]
        self.assertEqual(i18n.desc(r), "Automatic air conditioning")
        i18n.set_language("de")
        try:
            self.assertEqual(i18n.desc(r), "Klimaautomatik")
        finally:
            i18n.set_language("en")
        t = [r for r in get_table("E39").rows if r.section == TYP and r.key == "DD41"][0]
        self.assertEqual(i18n.desc(t), "523iA Sedan LHD")


class TypeInfo(unittest.TestCase):
    def _type(self, series, key):
        return [r for r in get_table(series).rows if r.section == TYP and r.key == key][0]

    def test_dd41(self):
        info = decode_type(self._type("E39", "DD41"))
        self.assertEqual(info.model, "523iA")
        self.assertEqual(info.body, "Sedan")
        self.assertEqual((info.engine.code, info.engine.fuel, info.engine.litres),
                         ("M52B25", "petrol", 2.5))
        self.assertEqual(info.gearbox, "Automatic")
        self.assertIn("Left-hand", info.steering)

    def test_m5_us(self):
        info = decode_type(self._type("E39", "DE93"))
        self.assertEqual(info.model, "M5")
        self.assertEqual(info.engine.code, "S62B50")
        self.assertAlmostEqual(info.engine.litres, 5.0)
        self.assertIn("M engine", info.engine.label())
        self.assertIn("USA", info.market)

    def test_every_type_keyword_known(self):
        unknown = {k for s in list_tables() for r in get_table(s).rows
                   if r.section == TYP for k in decode_type(r).unknown}
        self.assertEqual(unknown, set())


class BitMap(unittest.TestCase):
    def setUp(self):
        self.t = get_table("E39")
        self.bm = {(b.key, int(b.mask, 16)): b for b in bit_map(self.t, CAR)}

    def test_covers_every_set_bit(self):
        self.assertEqual(len(self.bm), bin(CAR.sa_int).count("1") + bin(CAR.vn_int).count("1"))

    def test_alarm_bit(self):
        b = self.bm[("SA", 0x4000)]
        self.assertEqual(b.keywords, ["DWA"])
        self.assertEqual(b.source, "SA/LA")
        self.assertEqual([r.key for r in b.rows], ["0302"])

    def test_march96_bit(self):
        b = self.bm[("VN", 0x2000)]
        self.assertIn("MAERZ96", b.keywords)
        self.assertEqual(b.source, "Supplement")
        self.assertEqual([r.key for r in b.rows], ["MA96"])

    def test_unexplained_bit_gets_hint(self):
        b = self.bm[("SA", 0x80)]
        self.assertFalse(b.explained)
        self.assertTrue(b.hint)
        self.assertEqual(b.keywords, ["LWR_MAN"])

    def test_gvn_and_type_bits(self):
        self.assertEqual(self.bm[("SA", 0x40)].source, "GVN")
        self.assertEqual(self.bm[("SA", 0x400)].source, "Type")


class Barcode(unittest.TestCase):
    def test_code39_table(self):
        self.assertEqual(len(set(CODE39.values())), len(CODE39))
        for ch, p in CODE39.items():
            self.assertEqual((len(p), p.count("1")), (9, 3), ch)

    def test_roundtrip(self):
        inv = {v: k for k, v in CODE39.items()}
        mods = code39_modules("53410000W")
        chars, cur = [], []
        for is_bar, w in mods:
            if len(cur) == 9:
                self.assertEqual((is_bar, w), (False, 1))  # gap
                chars.append(inv["".join("1" if x == 3 else "0" for x in cur)])
                cur = []
                continue
            cur.append(w)
        chars.append(inv["".join("1" if x == 3 else "0" for x in cur)])
        self.assertEqual("".join(chars), "*53410000W*")


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "pyzeko", *args], cwd=ROOT,
                              capture_output=True, text=True, timeout=60)

    def test_decode(self):
        p = self.run_cli("decode", *CAR_FMT, "--series", "E39")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("DD41", p.stdout)
        self.assertIn("KLIMAAUTOMATIK", p.stdout)
        self.assertIn("Automatic air conditioning", p.stdout)

    def test_decode_bits_and_german(self):
        p = self.run_cli("decode", *CAR_FMT, "--bits")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Bit map", p.stdout)
        self.assertIn("DWA = Anti-theft alarm system", p.stdout)
        self.assertIn("M52, petrol, 2.5 l", p.stdout)
        p = self.run_cli("--lang", "de", "decode", *CAR_FMT)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Klimaautomatik", p.stdout)
        self.assertNotIn("Bit map", p.stdout)

    def test_encode(self):
        p = self.run_cli("encode", "--date", "1996-02", "--type", "DD41",
                         "--sa", ",".join(CAR_SA), "--sup", ",".join(CAR_SUP))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("53410000-W", p.stdout)
        self.assertIn("0000002445-U", p.stdout)


@unittest.skipUnless(os.environ.get("QT_QPA_PLATFORM") == "offscreen" or os.environ.get("DISPLAY"),
                     "no display")
class Gui(unittest.TestCase):
    def test_smoke(self):
        from PyQt6.QtCore import QDate, QStandardPaths
        from PyQt6.QtWidgets import QApplication

        from pyzeko.gui import MainWindow
        QStandardPaths.setTestModeEnabled(True)   # keep QSettings out of the user's config
        app = QApplication.instance() or QApplication([])
        w = MainWindow()
        w.set_language("en")
        d = w.determine_tab
        d.date.setDate(QDate(1996, 2, 1))
        d.type_combo.setCurrentIndex(d.type_combo.findData("DD41"))
        d.codes.setText(" ".join(CAR_SA))
        d.add_codes()
        d.sup_table.set_checked(CAR_SUP)
        d.recompute()
        self.assertEqual(d.key_labels[0].text(), "53410000-W")
        self.assertEqual(d.key_labels[2].text(), "0000002445-U")
        it = w.interpret_tab
        for e, v in zip(it.inputs, CAR_FMT, strict=True):
            e.setText(v)
        it.recompute()
        self.assertEqual(it.result.type_row.key, "DD41")
        self.assertEqual(it.bitmap.rowCount(), 14)
        descs = [it.matches.item(i, 3).text() for i in range(it.matches.rowCount())]
        self.assertIn("Automatic air conditioning", descs)
        w.set_language("de")
        descs = [it.matches.item(i, 3).text() for i in range(it.matches.rowCount())]
        self.assertIn("Klimaautomatik", descs)
        w.set_language("en")
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
