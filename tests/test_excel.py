import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from bcu.excel import new_workbook


class ExcelTests(unittest.TestCase):
    def test_plain_values_only(self):
        for rows in [[], [[]], [[1], [2,3]], [["  =2+2"]], [["-cmd"]], [["@link"]],
                     [["'x"]], [["x\x00"]], [[10**19]], [[float("inf")]], [[{}]]]:
            self.assertFalse(new_workbook(rows)["ok"], rows)

    @patch("bcu.excel.subprocess.run")
    def test_dry_run_does_not_launch(self, run):
        rows = [["001", True], [None, 2]]
        d = new_workbook(rows)
        self.assertTrue(d["ok"])
        for file in ["a.xlsm", "../a.xlsx", "C:\\a.xlsx", "item.xlsx:stream"]:
            self.assertFalse(new_workbook(rows, file, d["data_sha256"])["ok"])
        self.assertEqual(new_workbook([[4]], "a.xlsx", d["data_sha256"])["error"], "PREVIEW_AGAIN")
        run.assert_not_called()

    @patch("bcu.excel.subprocess.run")
    def test_collision(self, run):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, BCU_EXCEL_ROOT=folder):
            target = Path(folder) / "sample.xlsx"
            target.write_bytes(b"original")
            data = [[2]]
            result = new_workbook(data, target.name, new_workbook(data)["data_sha256"])
            self.assertEqual(result["error"], "DESTINATION_EXISTS")
            self.assertEqual(target.read_bytes(), b"original")
            run.assert_not_called()

    @unittest.skipUnless(os.getenv("BCU_TEST_EXCEL") == "1", "Requires desktop Excel")
    def test_live_new_instance(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, BCU_EXCEL_ROOT=folder):
            data = [["编码", "数值", "启用"], ["001", 2.5, True], ["示例", 4, None]]
            result = new_workbook(data, "sample.xlsx", new_workbook(data)["data_sha256"])
            self.assertTrue(result.get("verified"), result)
            self.assertEqual(result["foreground_changes_seen"], 0)
            self.assertEqual([x.name for x in Path(folder).iterdir()], ["sample.xlsx"])
