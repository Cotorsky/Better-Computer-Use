import hashlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bcu.apps import app_route, comfy_json, vscode_snapshot


class Routes(unittest.TestCase):
    def test_known_hosts_and_modes(self):
        routes = app_route("all")["routes"]
        self.assertEqual(14, len(routes))
        self.assertEqual("local_new_file_only", app_route("Excel.exe")["mode"])
        self.assertEqual(4, sum(r["mode"] == "host_handoff" for r in routes))
        self.assertEqual("host_handoff", app_route("blender")["live_project"]["mode"])
        self.assertFalse(any(r["foreground_fallback"] for r in routes))
        self.assertEqual("after_effects", app_route("After Effects")["app"])
        self.assertEqual("photoshop", app_route("PS")["app"])
        self.assertEqual("browser", app_route("msedge.exe")["app"])
        self.assertEqual("local_read_only", app_route("Code.exe")["mode"])
        app_route("chrome")["probe"].clear()
        self.assertTrue(app_route("edge")["probe"])
        with self.assertRaises(ValueError):
            app_route("unknown")


class FileAdapters(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "approved"
        self.root.mkdir()
        self.src = self.root / "comfy.settings.json"
        self.src.write_bytes(('\ufeff{\r\n  "Comfy.Theme": "夜色",  "unknown": 1.2300e+01,\r\n'
                              '  "a/b~": [false, "keep\\u0020escaped"]\r\n}\r\n').encode())
        self.snapshot = self.base / "snapshot.json"
        env = patch.dict(os.environ, BCU_COMFY_ROOT=str(self.root),
                         BCU_VSCODE_SNAPSHOT=str(self.snapshot))
        env.start()
        self.addCleanup(env.stop)

    def test_disabled_by_default(self):
        with patch.dict(os.environ, BCU_COMFY_ROOT="", BCU_VSCODE_SNAPSHOT=""):
            with self.assertRaisesRegex(ValueError, "BCU_COMFY_ROOT"):
                comfy_json(self.src.name, {})
            with self.assertRaisesRegex(ValueError, "BCU_VSCODE_SNAPSHOT"):
                vscode_snapshot()

    def test_preserves_untouched_bytes_and_private_values(self):
        raw = self.src.read_bytes()
        preview = comfy_json(str(self.src), {})
        self.assertEqual(preview["source_sha256"], preview["output_sha256"])
        self.assertNotIn("夜色", str(preview))
        edits = {"/a~1b~0/0": True, "/Comfy.Theme": "星海"}
        proposed = comfy_json(self.src.name, edits)
        dest = self.root / "copy.json"
        self.assertFalse(dest.exists())
        report = comfy_json(self.src.name, edits, str(dest), preview["source_sha256"])
        expected = raw.replace(b"false", b"true").replace("夜色".encode(), "星海".encode())
        self.assertEqual(expected, dest.read_bytes())
        self.assertEqual(raw, self.src.read_bytes())
        self.assertEqual(set(edits), set(report["changed_paths"]))
        self.assertEqual(hashlib.sha256(expected).hexdigest(), report["output_sha256"])
        self.assertEqual(proposed["output_sha256"], report["output_sha256"])
        self.assertTrue(report["exported"])

    def test_destination_is_new_sibling_and_hash_required(self):
        edits = {"/Comfy.Theme": "light"}
        digest = comfy_json(self.src.name, edits)["source_sha256"]
        dest = self.root / "copy.json"
        dest.write_bytes(b"existing")
        for name in (self.src.name, "copy.json", "test.txt", "../other.json", "C:alias.json",
                     "test:stream.json", str(self.base / "other.json"), "file.json."):
            with self.subTest(name=name), self.assertRaises(ValueError):
                comfy_json(self.src.name, edits, name, digest)
        self.assertEqual(b"existing", dest.read_bytes())
        with self.assertRaisesRegex(ValueError, "expected_sha256"):
            comfy_json(self.src.name, edits, "new.json")
        self.src.write_bytes(b'{"Comfy.Theme":"changed"}')
        with self.assertRaisesRegex(ValueError, "changed"):
            comfy_json(self.src.name, edits, "new.json", digest)
        self.assertFalse((self.root / "new.json").exists())
        self.assertFalse(list(self.root.glob(".bcu-*")))

    def test_workflow_paths(self):
        src = self.root / "workflow.json"
        src.write_text('{"nodes":[{"id":42,"type":"Example","widgets_values":[3],'
                       '"pos":[2.5,3.5]}],"links":[[1,2]]}', encoding="utf-8")
        report = comfy_json(src.name, {"/nodes/0/widgets_values/0": 9, "/nodes/0/pos/0": 0.5})
        self.assertEqual("workflow", report["kind"])
        for key in ("/nodes/0/id", "/links/0/0", "/nodes/1/pos/0", "/nodes/0"):
            with self.assertRaises(ValueError):
                comfy_json(src.name, {key: 10})
        # A settings-like filename must not allow changing graph identifiers.
        self.src.write_bytes(src.read_bytes())
        with self.assertRaises(ValueError):
            comfy_json(self.src.name, {"/nodes/0/id": 99})
        src.write_text('{"5":{"class_type":"Example","inputs":{"seed":7,"image":["1",0]}}}')
        self.assertEqual("api_workflow", comfy_json(src.name, {"/5/inputs/seed": 8})["kind"])
        with self.assertRaises(ValueError):
            comfy_json(src.name, {"/5/inputs/image/1": 6})

    def test_malformed_and_type_changes(self):
        for changes in ({"/a~1b~0/0": 1}, {"/unknown": float("nan")}, {"/a": "x"}, {"": []}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                comfy_json(self.src.name, changes)
        for raw in (b'{"a":1,"a":2}', b'{"x":NaN}', b'{"a":0,}', b'{}x', b'["x"]', b"\xff"):
            self.src.write_bytes(raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                comfy_json(self.src.name, {})

    def test_root_escape_and_hardlinks(self):
        outside = self.base / self.src.name
        outside.write_bytes(self.src.read_bytes())
        for name in (str(outside), "../comfy.settings.json", r"\\host\folder\file.json"):
            with self.assertRaises(ValueError):
                comfy_json(name, {})
        os.link(outside, self.root / "linked.json")
        with self.assertRaises(ValueError):
            comfy_json("linked.json", {})

    def _save(self, mode, age):
        data = {"schema": "bcu.vscode.1", "mode": mode,
                "updated_ms": time.time_ns() // 1_000_000 - age * 1000,
                "workspace_folders": 1, "visible_editors": 1, "private": "secret",
                "active": {"language": "python", "dirty": True, "lines": 10,
                           "line": 3, "column": 1, "source": "secret",
                           "diagnostics": dict(error=1, warning=2, information=0, hint=0)}}
        self.snapshot.write_text(json.dumps(data), encoding="utf-8")

    def test_fresh_snapshot_is_filtered(self):
        self._save("manual", 65)
        result = vscode_snapshot()
        self.assertEqual("fresh", result["status"])
        self.assertNotIn("secret", str(result))
        self.assertEqual(2, result["active"]["diagnostics"]["warning"])
        self.assertIsNone(result["workspace_diagnostics"])

    def test_workspace_snapshot_aggregates_and_rejects_inconsistent_counts(self):
        self._save("live", 1)
        data = json.loads(self.snapshot.read_bytes())
        data["schema"] = "bcu.vscode.2"
        data["workspace_diagnostics"] = {
            "affected_files": 2, "file": "secret path",
            "totals": dict(error=0, warning=4, information=1, hint=0, sample="secret"),
            "files_by_severity": dict(error=0, warning=2, information=1, hint=0),
        }
        self.snapshot.write_text(json.dumps(data), encoding="utf-8")
        report = vscode_snapshot()["workspace_diagnostics"]
        self.assertNotIn("secret", str(report))
        self.assertEqual("warning", report["highest_severity"])
        self.assertEqual(2, report["files_by_severity"]["warning"])
        self.assertEqual(4, report["totals"]["warning"])
        self.assertEqual("reported_only", report["coverage"])
        data["workspace_diagnostics"]["affected_files"] = 1
        self.snapshot.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            vscode_snapshot()

    def test_workspace_diagnostics_expire_and_hide_totals(self):
        self._save("manual", 301)
        data = json.loads(self.snapshot.read_bytes())
        data.update(schema="bcu.vscode.2", workspace_diagnostics={"private": "secret"})
        self.snapshot.write_text(json.dumps(data), encoding="utf-8")
        result = vscode_snapshot()
        self.assertEqual("expired", result["status"])
        self.assertNotIn("workspace_diagnostics", result)

    def test_stale_snapshot_never_returns_editor_metadata(self):
        for mode, age in (("live", 30), ("manual", 300), ("stopped", 0)):
            self._save(mode, age)
            result = vscode_snapshot()
            self.assertNotIn("active", result)
            self.assertEqual(0, result["expires_in_seconds"])
        self._save("manual", -10)
        with self.assertRaises(ValueError):
            vscode_snapshot()


if __name__ == "__main__":
    unittest.main()
