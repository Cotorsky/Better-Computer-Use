"""Packaging and permission boundaries, without touching the user's real settings."""
from pathlib import Path
import json
import os
import sys
import unittest
from unittest.mock import patch
import tomllib
from tempfile import TemporaryDirectory
from bcu import server, live
from scripts.register import config_text, change

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from install_plugin import preferences, _same_unrelated, MARKET, ID, NAME, VERSION
from bcu_profile import read_service,cache_dir
from restore_legacy import merge, restore


class PluginTests(unittest.TestCase):
    def test_packaged_identity(self):
        meta=json.loads((ROOT/"plugin/.codex-plugin/plugin.json").read_text(encoding="utf8"))
        market=json.loads((ROOT/"plugin/marketplace.json").read_text(encoding="utf8"))
        self.assertEqual((meta["name"],meta["version"]),(NAME,VERSION))
        self.assertEqual(market["name"],MARKET)
        self.assertEqual(market["plugins"][0]["source"]["path"],"./plugins/"+NAME)
        self.assertEqual(meta["mcpServers"],"./.mcp.json")

    def test_only_expected_grants(self):
        old={"BCU_CAPTURE":"0","BCU_ALLOW_ACTIONS":"wifi.connect,brightness.set",
             "example_secret":"private", "BCU_COMFY_ROOT":"workspace"}
        env=preferences(Path("local"),old,True)
        self.assertNotIn("example_secret",env)
        self.assertEqual(env["BCU_COMFY_ROOT"],"workspace")
        self.assertEqual(env["BCU_CAPTURE"],"1")
        self.assertEqual(env["BCU_VSCODE_MANUAL_ONLY"],"1")
        actions=set(env["BCU_ALLOW_ACTIONS"].split(","))
        self.assertIn("input.set",actions)
        self.assertFalse(actions & {"wifi.connect","brightness.set"})
        window=set(env["BCU_WINDOW_ACTIONS"].split(","))
        self.assertTrue(window<=live.ACTIONS)
        self.assertTrue({"text.append","report.reveal","list.select","control.invoke"}<=window)
        self.assertNotIn("editor.append",window)
        self.assertEqual(window, live.ACTIONS - {"editor.append","editor.scroll","editor.select"})
        self.assertEqual(len(window),25)
        self.assertEqual(len(actions),10)
        off=preferences(Path("local"),old,False)
        self.assertEqual((off["BCU_CAPTURE"],off["BCU_WINDOW_ACTIONS"],off["BCU_ALLOW_ACTIONS"]),("0","",""))

    def test_preserve_configuration(self):
        legacy=b'[features]\nexample=true\n'+config_text(sys.executable, Path("workspace")).encode()
        new=change(legacy,"",True)+b'\n[plugins."better-computer-use@bcu-local"]\nenabled=true\n'
        self.assertTrue(_same_unrelated(legacy,new))
        self.assertFalse(_same_unrelated(legacy,new.replace(b'example=true',b'example=false')))
        self.assertFalse(_same_unrelated(legacy,new+b'\n[plugins.other]\nenabled=false\n'))

    def test_prevent_duplicate_or_redirected_service(self):
        with TemporaryDirectory() as tmp:
            home=Path(tmp)
            cfg=home/"config.toml"
            active=f'[plugins."{ID}"]\nenabled=true\n'
            cfg.write_text(active+config_text(sys.executable,Path("workspace")))
            with self.assertRaisesRegex(ValueError,"Duplicate"):
                read_service(home)
            cfg.write_text(active)
            root=cache_dir(home)
            root.mkdir(parents=True)
            (root/".mcp.json").write_text(json.dumps({"mcpServers":{"bcu":{"command":"wrong.exe","args":[]}}}))
            with self.assertRaisesRegex(ValueError,"interpreter"):
                read_service(home)

    def test_restore_preserves_newer_settings_and_rejects_duplicates(self):
        legacy=config_text(ROOT/".venv/Scripts/python.exe",Path("sample")).encode("utf8")
        current=b'[features]\nother=true\n'
        result=merge(current,b'[features]\nother=false\n'+legacy)
        self.assertTrue(tomllib.loads(result.decode())["features"]["other"])
        self.assertEqual(change(result,"",True),current)
        with self.assertRaises(ValueError):
            merge(result,legacy)
        with self.assertRaises(RuntimeError):
            merge(current+f'[plugins."{ID}"]\nenabled=true\n'.encode(),legacy)
        with self.assertRaises(ValueError):
            restore("../backups/foreign")

    def test_text_never_switches_ime(self):
        with patch("bcu.server._system") as system, patch.object(
                live.desktop,"_with_binding",side_effect=lambda key,callback:callback(object())), patch.object(
                live.desktop,"_children",return_value={"controls":[{"hwnd":12,"visible":True,
                    "enabled":True,"class_name":"RichEdit20W"}]}),patch.object(
                server.window_plans,"preview",return_value={"ok":True,"enabled":True}) as submit:
            result=server.bcu_text_preview("bind","中文",12)
            submit.assert_called_once_with("bind","text.append",{"child_hwnd":12,"text":"中文"})
            self.assertFalse(result["uses_ime"] or result["simulated_keystrokes"] or result["clipboard"])
            self.assertFalse(server.bcu_text_preview("bind","中文",12,"both")["ok"])
            self.assertFalse(server.bcu_text_preview("bind","中文",13)["ok"])
            system.assert_not_called()

    def test_global_mode_prevents_plan_not_unicode(self):
        with patch.dict(os.environ,BCU_ALLOW_ACTIONS="input.set"),patch.object(
                server,"_system",side_effect=[{"ok":True},{"ok":True,"per_app":False}]):
            out=server.bcu_system_preview("input.set",{"hwnd":33,"pid":400,"layout":"00000409"})
            self.assertTrue(out["enabled"])
            self.assertFalse(out["available"])
            self.assertNotIn("plan",out)
            self.assertEqual(out["for_text"],"bcu_text_preview")
