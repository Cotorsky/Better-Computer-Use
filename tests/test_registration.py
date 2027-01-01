import unittest
from pathlib import Path
import tomllib
from scripts.register import change, config_text, AUDIO, WINDOWS, upgrade
import sys
from bcu.policy import WRITES


class RegistrationTests(unittest.TestCase):
    def test_update_managed_settings(self):
        raw = config_text(sys.executable, Path("目录"), audio=True)
        raw = raw.replace('BCU_WINDOW_ACTIONS = ""\n', '').replace('BCU_VSCODE_EXE = ""\n', '')
        original = b"# comment\r\n"
        current = original + raw.encode()
        data = upgrade(current, True, "Code.exe")
        cfg = tomllib.loads(data.decode())["mcp_servers"]["bcu"]["env"]
        self.assertEqual(cfg["BCU_CAPTURE"], "0")
        self.assertEqual(cfg["BCU_ALLOW_ACTIONS"], AUDIO)
        self.assertEqual(cfg["BCU_WINDOW_ACTIONS"], WINDOWS)
        self.assertEqual(data, upgrade(data, True, "Code.exe"))
        self.assertEqual(change(data, "", True), original)
        with self.assertRaises(ValueError):
            upgrade(data, True, "other.exe")

    def test_idempotent_removal_preserves_other_edits(self):
        for raw in (b"", b"\xef\xbb\xbf# ok\r\n", b'[mcp_servers.other]\r\ncommand="x"'):
            block = config_text("python", Path("测试"), audio=True)
            cfg = change(raw, block, False)
            with self.assertRaises(ValueError):
                change(cfg, block, False)
            later = b"\n[features]\nexample=true\n"
            self.assertEqual(change(cfg + later, "", True), raw + later)

    def test_opt_in(self):
        defaults = tomllib.loads(config_text("python", Path(".")))["mcp_servers"]["bcu"]["env"]
        self.assertEqual(defaults["BCU_ALLOW_ACTIONS"], "")
        self.assertEqual(defaults["BCU_CAPTURE"], "0")
        self.assertEqual(set(AUDIO.split(",")), WRITES - {"wifi.connect", "input.set", "brightness.set"})
