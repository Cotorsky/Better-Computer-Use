"""Packaging and permission boundaries, without touching the user's real settings."""
from pathlib import Path
import json
import hashlib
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
from install_plugin import (preferences, _same_unrelated, MARKET, ID, NAME, VERSION,
                            SYSTEM, WINDOW_ACTIONS, OPTIONAL, _legacy, ensure_rules)
from bcu_profile import read_service,cache_dir
from restore_legacy import merge, restore
from install_plugin import verify_files, deploy
from check_publication import content_flags, path_flags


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
             "example_secret":"private", "BCU_COMFY_ROOT":str(ROOT/"workspace")}
        env=preferences(ROOT,old,{"BCU_CAPTURE":"1","BCU_ALLOW_ACTIONS":SYSTEM,
                                  "BCU_WINDOW_ACTIONS":WINDOW_ACTIONS})
        self.assertNotIn("example_secret",env)
        self.assertEqual(env["BCU_COMFY_ROOT"],str(ROOT/"workspace"))
        self.assertEqual(env["BCU_CAPTURE"],"1")
        self.assertEqual(env["BCU_VSCODE_MANUAL_ONLY"],"1")
        actions=set(env["BCU_ALLOW_ACTIONS"].split(","))
        self.assertIn("input.set",actions)
        self.assertFalse(actions & {"wifi.connect","brightness.set"})
        window=set(env["BCU_WINDOW_ACTIONS"].split(","))
        self.assertTrue(window<=live.ACTIONS)
        self.assertTrue({"text.append","report.reveal","list.select","control.invoke"}<=window)
        self.assertNotIn("editor.append",window)
        self.assertEqual(window, live.ACTIONS - set(OPTIONAL.split(",")))
        self.assertEqual(window|set(OPTIONAL.split(",")),live.ACTIONS)
        self.assertEqual(len(window),25)
        self.assertEqual(len(actions),10)
        off=preferences(ROOT,{})
        self.assertEqual((off["BCU_CAPTURE"],off["BCU_WINDOW_ACTIONS"],off["BCU_ALLOW_ACTIONS"]),("0","",""))

    def test_public_install_preserves_explicit_settings_only(self):
        for k,v in (("BCU_CAPTURE","yes"),("PATH","fake"),("BCU_WINDOW_ACTIONS","*"),
                    ("BCU_ALLOW_ACTIONS","volume.set,volume.set"),("BCU_WPF_RULES","relative")):
            with self.subTest(key=k), self.assertRaises(ValueError):
                preferences(ROOT,{}, {k:v})
        enabled={"BCU_WINDOW_ACTIONS":"text.append","BCU_ALLOW_ACTIONS":"audio.mute","BCU_CAPTURE":"0"}
        updated=preferences(ROOT,enabled)
        self.assertEqual({k:updated[k] for k in enabled},enabled)
        self.assertNotIn("rich.append",updated["BCU_WINDOW_ACTIONS"])

    def test_refresh_is_not_an_install_or_permission_change(self):
        with TemporaryDirectory() as tmp,patch.dict(os.environ,CODEX_HOME=tmp):
            with self.assertRaisesRegex(ValueError,"managed installation"):
                deploy(True,refresh=True)
            with self.assertRaisesRegex(ValueError,"cannot change policy"):
                deploy(True,{"BCU_WINDOW_ACTIONS":"codex.submit"},refresh=True)
            self.assertEqual(list(Path(tmp).iterdir()),[])
        example=json.loads((ROOT/"examples/codex-drafts-only.json").read_bytes())
        grants=preferences(ROOT,{},example)["BCU_WINDOW_ACTIONS"]
        self.assertEqual(set(grants.split(",")),{"codex.fill","codex.append","codex.edit","codex.delete"})

    def test_preserve_configuration(self):
        legacy=b'[features]\nexample=true\n'+config_text(sys.executable, Path("workspace")).encode()
        new=change(legacy,"",True)+b'\n[plugins."better-computer-use@bcu-local"]\nenabled=true\n'
        self.assertTrue(_same_unrelated(legacy,new))
        self.assertFalse(_same_unrelated(legacy,new.replace(b'example=true',b'example=false')))
        self.assertFalse(_same_unrelated(legacy,new+b'\n[plugins.other]\nenabled=false\n'))

    def test_network_paths_and_streams_never_reach_io(self):
        for path in ("//test.invalid/share/rule.json","//?/UNC/test.invalid/share/rule.json",
                     "C:/Example/rule.json:extra","C:/Example/../rule.json","C:/Example./file.json"):
            with self.subTest(path=path),self.assertRaisesRegex(ValueError,"absolute local path"):
                preferences(ROOT,{},{"BCU_OWNER_RULES":path})

    def test_cache_file_set_checked(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp).resolve()
            (d/".codex-plugin").mkdir()
            files=(".mcp.json",".codex-plugin/plugin.json","module.py")
            for name in files:
                (d/name).write_bytes(b"{}")
            (d/"contents.json").write_text(json.dumps({name:hashlib.sha256(b"{}").hexdigest() for name in files}))
            (d/"__pycache__").mkdir()
            (d/"__pycache__/module.cpython-313.pyc").write_bytes(b"")
            self.assertEqual(verify_files(d),3)
            (d/"additional.pth").write_bytes(b"")
            with self.assertRaisesRegex(RuntimeError,"Unindexed"):
                verify_files(d)

    def test_release_audit_detects_private_paths_and_ignored_files(self):
        for path in ("folder/policy.json","user.private.txt","local/plan.txt","my-policy.local.json"):
            self.assertIn("private_path",path_flags(path))
        self.assertIn("user_dir",content_flags(("C:/Use"+"rs/示例用户/private").encode()))
        self.assertIn("service_token",content_flags(b"ghp_"+b"T"*30))
        self.assertFalse(content_flags(b"public example"))

    def test_concurrent_unrelated_edit_preserves_active_registration(self):
        with TemporaryDirectory() as temp:
            home=Path(temp).resolve()
            cfg=home/"config.toml"
            cfg.write_bytes(b"[features]\nexample=false\n")
            def prepare(source,*args):
                source.mkdir()
                return source
            def register(home,source,registered=False):
                cfg.write_bytes(f'[features]\nexample=true\n[plugins."{ID}"]\nenabled=true\n'.encode())
                cache_dir(home).mkdir(parents=True)
                raise RuntimeError("simulation")
            with patch.dict(os.environ,CODEX_HOME=str(home)),patch("install_plugin.prepare",prepare), \
                 patch("install_plugin.verify_files"),patch("install_plugin.registration",register):
                with self.assertRaisesRegex(RuntimeError,"Concurrent Codex settings"):
                    deploy(True)
            self.assertTrue(tomllib.loads(cfg.read_text())["features"]["example"])
            self.assertTrue(cache_dir(home).exists())
            self.assertTrue((home/"bcu-local-marketplace").exists())

    def test_old_installer_cannot_add_duplicate_service(self):
        with self.assertRaisesRegex(ValueError,"already provides"):
            change(f'[plugins."{ID}"]\nenabled=true\n'.encode(),config_text(sys.executable,ROOT),False)

    def test_reject_disabled_or_restricted_legacy(self):
        original=config_text(ROOT/".venv/Scripts/python.exe",ROOT/"workspace",audio=True)
        for field in ('enabled=false','disabled_tools=["bcu_system_apply"]',
                      'enabled_tools=["bcu_system_read"]','default_tools_approval_mode="prompt"'):
            value=original.replace("[mcp_servers.bcu]", "[mcp_servers.bcu]\n"+field).encode()
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,"custom MCP"):
                _legacy(value)

    def test_explicit_rule_disablement_survives_upgrade(self):
        with TemporaryDirectory() as tmp:
            home=Path(tmp)
            policy={"BCU_WINDOW_ACTIONS":"owner.select","BCU_OWNER_RULES":"",
                    "BCU_EDITOR_EXE":"","BCU_EVERYTHING_EXE":""}
            before=preferences(home,{},policy)
            self.assertEqual(preferences(home,before),before)
            folder=home/"bcu-rules"
            folder.mkdir()
            old=folder/"owner.json"
            old.write_text('{"version":1,"rules":[{"custom":true}]}')
            ensure_rules(home,before)
            with self.assertRaisesRegex(ValueError,"previously unconfigured"):
                ensure_rules(home,preferences(home,{}))
            self.assertIn("custom",old.read_text())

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
