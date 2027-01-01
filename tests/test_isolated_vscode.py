import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bcu import isolated


class IsolatedDiagnostics(unittest.TestCase):
    def test_invalid_or_oversized_sample_denied_before_launch(self):
        cases = [
            ("python", "pass", "UNSUPPORTED_LANGUAGE"),
            ("json", None, "INVALID_SAMPLE"),
            ("json", "", "INVALID_SAMPLE"),
            ("json", "\x00", "INVALID_SAMPLE"),
            ("json", "\ud800", "INVALID_SAMPLE"),
            ("javascript", "x" * 65537, "SAMPLE_TOO_LARGE"),
            ("typescript", "测" * 22000, "SAMPLE_TOO_LARGE"),
            ("json", '{"$schema":"file:///other.json"}', "SCHEMA_REFERENCES_DISABLED"),
            ("json", r'{"\u0024sc\u0068ema":null}', "SCHEMA_REFERENCES_DISABLED"),
        ]
        with patch.object(isolated, "run_vscode") as launcher:
            for language, source, expected in cases:
                with self.subTest(language=language, expected=expected):
                    self.assertEqual(isolated.vscode_diagnostics(language, source),
                                     {"ok": False, "error": expected})
            launcher.assert_not_called()

    def test_absent_executable_never_launches_or_searches_path(self):
        with patch.dict(os.environ, BCU_VSCODE_EXE=""), patch.object(isolated, "run_vscode") as launcher:
            result = isolated.vscode_diagnostics("typescript", "const answer = 42;")
            self.assertEqual("VSCODE_NOT_CONFIGURED", result["error"])
            launcher.assert_not_called()

    def test_fresh_profile_and_environment_have_no_inherited_handles_to_user_data(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp, patch.dict(os.environ, {
            "SystemRoot": "C:\\Windows", "VSCODE_IPC_HOOK_CLI": "private",
            "NODE_OPTIONS": "private", "BCU_OTHER": "private", "API_KEY": "private",
        }):
            root = Path(tmp).absolute()
            env = isolated._prepare(root, "json", '{"sample":true}')
            self.assertNotIn("private", str(env))
            self.assertEqual(str(root), env["USERPROFILE"])
            self.assertFalse(list((root / "extensions").iterdir()))
            prefs = json.loads((root / "profile" / "User" / "settings.json").read_bytes())
            self.assertFalse(prefs["json.schemaDownload.enable"])
            self.assertTrue(prefs["typescript.disableAutomaticTypeAcquisition"])
            self.assertNotIn("trust", str(prefs))
            self.assertEqual({"package.json", "isolated_diagnostics.js"},
                             {p.name for p in (root / "runner").iterdir()})

    def test_response_allowlist(self):
        with tempfile.TemporaryDirectory(dir=".") as tmp:
            root = Path(tmp)
            result = root / "result.json"
            raw = {"ok": True, "version": "1.100.1", "language": "json",
                   "counts": {"error": 1, "warning": 0, "information": 0, "hint": 0},
                   "path": "private", "issues": [
                       {"line": 2, "column": 7, "severity": "error", "code": 516, "text": "private"},
                   ]}
            result.write_text(json.dumps(raw))
            parsed = isolated._report(root, "json", 0, 3)
            self.assertTrue(parsed["ok"])
            self.assertNotIn("private", json.dumps(parsed["issues"]))
            self.assertNotIn("path", parsed)
            self.assertEqual("INVALID_RESULT", isolated._report(root, "typescript", 0, 3)["error"])
            raw["counts"]["error"] = 0
            result.write_text(json.dumps(raw))
            self.assertEqual("INVALID_RESULT", isolated._report(root, "json", 0, 3)["error"])
            raw = {"ok": False, "error": "private"}
            result.write_text(json.dumps(raw))
            self.assertEqual({"ok": False, "error": "HOST_FAILED"}, isolated._report(root, "json", 1, 3))

    def test_failed_isolation_has_no_foreground_fallback(self):
        with patch.dict(os.environ, BCU_VSCODE_EXE="configured"), \
                patch.object(isolated, "_installation", return_value=Path("Code.exe")), \
                patch.object(isolated, "run_vscode", side_effect=isolated.IsolatedHostError(
                    "ISOLATION_NOT_VERIFIED")) as launcher:
            if os.name == "nt":
                with patch.object(isolated, "_prepare", return_value={}), \
                        patch.object(isolated.tempfile, "TemporaryDirectory") as scratch:
                    scratch.return_value.__enter__.return_value = "fixture"
                    result = isolated.vscode_diagnostics("json", "{}")
                self.assertEqual("ISOLATION_NOT_VERIFIED", result["error"])
                launcher.assert_called_once()
            else:
                self.assertEqual("WINDOWS_REQUIRED", isolated.vscode_diagnostics("json", "{}")["error"])
                launcher.assert_not_called()


@unittest.skipUnless(os.name == "nt" and os.environ.get("BCU_TEST_VSCODE") == "1",
                     "Set BCU_TEST_VSCODE=1 and BCU_VSCODE_EXE to run isolated integration tests")
class RealVscodeDiagnostics(unittest.TestCase):
    def verify(self, language, source):
        result = isolated.vscode_diagnostics(language, source)
        self.assertTrue(result.get("ok"), result)
        self.assertNotIn("private_sample", json.dumps(result))
        self.assertTrue(result["isolation"]["private_window_verified"])
        self.assertGreater(result["isolation"]["input_desktop_checks"], 1)
        self.assertFalse(result["isolation"]["project_opened"])
        self.assertFalse(result["isolation"]["third_party_extensions"])
        self.assertFalse(result["isolation"]["sample_executed"])
        return result

    def test_invalid_inputs(self):
        for language, source, code in (
            ("json", '{\n"private_sample": }', 516),
            ("typescript", 'const private_sample: number = "oops";', 2322),
            ("javascript", "const private_sample = ;", 1109),
        ):
            with self.subTest(language=language):
                result = self.verify(language, source)
                self.assertGreater(result["counts"]["error"], 0)
                self.assertIn(code, [item["code"] for item in result["issues"]])

    def test_clean_inputs(self):
        for language, source in (
            ("json", '{"private_sample": [1, true, null]}'),
            ("typescript", "const private_sample: number[] = [1, 2]; private_sample.map(x => x * 2);"),
            ("javascript", "throw new Error('private_sample');"),
        ):
            with self.subTest(language=language):
                self.assertEqual(0, self.verify(language, source)["counts"]["error"])
