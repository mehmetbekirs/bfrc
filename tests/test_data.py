import unittest
import json
from pathlib import Path
import tempfile
from contextlib import redirect_stdout
import io
from datetime import date
from unittest.mock import patch
import build


class DataTests(unittest.TestCase):
    def test_missing_is_not_zero(self):
        rows = build.validate([{"date":"2026-10-09","value":"."},
            {"date":"2026-10-08","value":"0"}], date(2026,10,12))
        self.assertEqual(rows, [{"date":"2026-10-08","value":0.0}])

    def test_reject_bad_values(self):
        for row in [{"date":"2026-10-13","value":1},
                    {"date":"2026-10-09","value":"nan"}]:
            with self.assertRaises(build.DataError):
                build.validate([row], date(2026,10,12))

    def test_spread_uses_common_dates_and_bp(self):
        records = {"a":{"observations":[{"date":"2026-10-08","value":4.5},
            {"date":"2026-10-09","value":4.6}], "fetched_at":"2026-10-12", "max_age_days":7},
            "b":{"observations":[{"date":"2026-10-09","value":3.6}],
            "fetched_at":"2026-10-12", "max_age_days":7}}
        fig, _ = build.make_figure({"title":"Test", "unit":"bp", "source":"Test",
            "spread":["a","b"], "multiplier":100}, records, date(2026,10,12))
        self.assertEqual(list(fig.data[0].x), ["2026-10-09"])
        self.assertAlmostEqual(fig.data[0].y[0], 100)
        self.assertTrue(any(a.text == "Grafik: Mehmet Faruk Bekir" for a in fig.layout.annotations))

    def test_network_error_cannot_leak_key(self):
        client = unittest.mock.Mock()
        client.get.side_effect = build.requests.RequestException("api_key=TOP_SECRET")
        with self.assertRaises(build.DataError) as raised:
            build.get_json(client, "https://example.org")
        self.assertNotIn("TOP_SECRET", str(raised.exception))

    def test_fred_parser(self):
        client = unittest.mock.Mock()
        client.get.return_value.status_code = 200
        client.get.return_value.json.return_value = {"count":2,"observations":[
            {"date":"2026-10-08","value":"3.8"},{"date":"2026-10-09","value":"."}]}
        with patch.dict(build.os.environ, {"FRED_API_KEY":"test-key"}):
            data = build.fetch_fred(client, {"code":"DGS2"}, "2020-01-01", date(2026,10,12))
        self.assertEqual(data, [{"date":"2026-10-08","value":3.8}])

    def test_complete_api_failure_preserves_cache_and_labels_output(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "state").mkdir()
            cache = {"us2y":{"provider":"fred","code":"DGS2",
                "fetched_at":"2026-10-01T10:00:00+03:00",
                "observations":[{"date":"2026-10-01","value":3.8}]}}
            (root / "state/cache.json").write_text(json.dumps(cache))
            cfg = {"start_date":"2020-01-01","logo_path":"assets/bfrc-logo.png",
                "series":[{"id":"us2y","provider":"fred","code":"DGS2",
                           "enabled":True,"max_age_days":7}],
                "charts":[{"id":"test","title":"Test","unit":"%","source":"FRED",
                           "series":[{"id":"us2y","label":"2Y"}]}]}
            with patch.object(build, "ROOT", root), patch.object(build, "CONFIG", cfg), \
                 patch.object(build, "fetch_fred", side_effect=build.DataError("API kesintisi")), \
                 redirect_stdout(io.StringIO()):
                build.build()
            html = (root / "dist/index.html").read_text()
            status = json.loads((root / "dist/status.json").read_text())
            self.assertIn("SON BAŞARILI VERİ", status["charts"][0]["status"])
            self.assertIn("API kesintisi", html)
            self.assertTrue((root / "dist/all_failed.flag").exists())
            self.assertEqual(json.loads((root / "state/cache.json").read_text()), cache)

    def test_wrong_series_cache_cannot_be_reused(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "state").mkdir()
            (root / "state/cache.json").write_text(json.dumps({"us2y":{
                "provider":"fred","code":"SOME_OTHER_SERIES","observations":[]}}))
            with patch.object(build, "ROOT", root), \
                 patch.object(build, "fetch_fred", side_effect=build.DataError("API kesintisi")):
                with self.assertRaises(build.DataError):
                    build.build()

    def test_excel_sheet_names_are_short_clean_and_unique(self):
        used = set()
        title = "Özel Sektörün Yurt Dışından Sağladığı Uzun Vadeli Kredi Borcu"
        first = build.excel_sheet_name(title, used)
        second = build.excel_sheet_name(title, used)
        self.assertLessEqual(len(first), 31)
        self.assertLessEqual(len(second), 31)
        self.assertNotEqual(first.lower(), second.lower())
        self.assertNotIn("/", build.excel_sheet_name("A/B:C?", set()))

    def test_excel_export_merges_net_fx_into_one_sheet_and_is_deterministic(self):
        import time
        import openpyxl
        def obs(*pairs):
            return {"observations": [{"date": d, "value": v} for d, v in pairs]}
        records = {
            build.FX_LEVEL_CODE: obs(("2026-11-02", 100.0), ("2026-11-03", 110.0)),
            "BFRC.NETFX.TREASURYEX": obs(("2026-11-02", 90.0), ("2026-11-03", 95.0)),
            build.FX_EX_GOLD_LEVEL: obs(("2026-11-03", -50.0)),
            build.FX_CHANGE_CODE: obs(("2026-11-03", 10.0)),
        }
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder) / "a.xlsx", Path(folder) / "b.xlsx"
            build.write_excel_export(first, records)
            time.sleep(1.1)  # a changing clock must not change the file
            build.write_excel_export(second, records)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            book = openpyxl.load_workbook(first)
            self.assertEqual(book.sheetnames, ["Hakkında", "Yöntem", "Net Döviz Pozisyonu"])
            sheet = book["Net Döviz Pozisyonu"]
            headers = [c.value for c in sheet[1]]
            self.assertIn("Swap hariç net döviz pozisyonu (Hazine dahil)", headers)
            self.assertIn("Swap ve Hazine hariç net döviz pozisyonu", headers)
            self.assertIn("Swap ve Hazine hariç net döviz pozisyonu, altın etkisi çıkarılmış", headers)
            self.assertEqual(sheet.max_row, 3)
            self.assertEqual(sheet.cell(3, 2).value, 110.0)
            self.assertIsNone(sheet.cell(2, 4).value)

    def test_excel_export_derived_columns_are_formulas_over_raw_inputs(self):
        import openpyxl
        def obs(*pairs):
            return {"observations": [{"date": d, "value": v} for d, v in pairs], "unit": "x", "name": "n"}
        months = [f"{y}-{m:02d}-01" for y in (2025, 2026) for m in range(1, 13)]
        records = {"TP.GENENDEKS.T1": obs(*[(d, 100.0 + i) for i, d in enumerate(months)]),
                   "TP.AB.A02": obs(("2026-01-02", 3000.0)), "TP.AB.A10": obs(("2026-01-02", 1000.0))}
        charts = [{"id": "enf", "name": "Enf", "unit": "%", "lines": [build.line("TP.GENENDEKS.T1", "TUFE", 1, "yoy")]},
                  {"id": "net-dis", "name": "NDV", "unit": "Milyar TL", "lines": [build.line("BFRC.DAILY.NDV", "NDV", 1e-6)]}]
        records["BFRC.DAILY.NDV"] = obs(("2026-01-02", 2000.0))
        with tempfile.TemporaryDirectory() as folder, patch.object(build, "CURATED_CHARTS", charts):
            target = Path(folder) / "f.xlsx"
            build.write_excel_export(target, records)
            book = openpyxl.load_workbook(target)
            enf = book["Enf"]
            self.assertTrue(str(enf["B14"].value).startswith("=IFERROR("))
            self.assertIn("EDATE", enf["B14"].value)
            ndv = book["Net Dış Varlıklar (Günlük)"]
            self.assertIn("-", ndv["B2"].value)
            self.assertEqual(ndv["D2"].value, 3000.0)  # raw EVDS input kept as a value
            how = [r[3].value for r in book["Yöntem"].iter_rows(min_row=2)]
            self.assertTrue(any("Net dış varlıklar" in (h or "") for h in how))

    def test_excel_export_without_data_fails_instead_of_writing_empty_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "x.xlsx"
            with self.assertRaises(build.DataError):
                build.write_excel_export(target, {})
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
