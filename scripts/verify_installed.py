"""Probe only an independent, synthetic offscreen window, through the installed plugin."""
import asyncio
import hashlib
import json
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

sys.path.insert(0,str(Path(__file__).absolute().parent))
from bcu_profile import read_service,VERSION
from bcu import scroll


async def verify():
    import ctypes as ct
    import win32process
    cfg=read_service()
    if cfg["env"].get("BCU_PROFILE")!="plugin":
        raise RuntimeError("Expected the packaged plugin")
    params=StdioServerParameters(command=cfg["command"],args=cfg["args"],env=cfg["env"])
    async with stdio_client(params) as streams:
        async with ClientSession(*streams) as client:
            await client.initialize()
            async def call(method,**args):
                r=await client.call_tool("bcu_"+method,args)
                if method=="snapshot" and r.content[0].type=="image":
                    return hashlib.sha256(r.content[0].data.encode("ascii")).digest()
                return json.loads(r.content[0].text)
            caps=await call("capabilities")
            if not caps["snapshot_enabled"] or "text.append" not in caps["enabled_window_actions"]:
                raise RuntimeError("This optional off-screen sample needs capture and text.append. For a disposable home use scripts/trial_upgrade.py --sample.")
            assert caps["profile"]=="plugin" and caps["version"]==VERSION
            assert not caps["global_input"] and not caps["arbitrary_window_writes"]
            assert not caps["direct_text_requires_ime"]
            if "--verify-upgrade-policy" in sys.argv:
                assert "input.set" in caps["enabled_writes"] and not caps["editor_configured"]
                assert not {"wifi.connect","brightness.set"}.intersection(caps["enabled_writes"])
                expected={a for a in caps["window_action_types"]
                          if a.split(".")[0] not in ("editor","rich","chromium","owner","viewport","codex")}
                if "--codex-enabled" in sys.argv:
                    expected.update(("codex.fill","codex.append","codex.edit","codex.delete","codex.submit"))
                assert set(caps["enabled_window_actions"])==expected
                assert len(caps["enabled_writes"])==10
                assert caps["declared_rule_counts"]==dict(control=0,widget=0,qt=0,wpf=0,electron=0,owner=0,rich=0,chromium=0,viewport=0)
            print("Active",caps["version"],caps["profile"],"tools",len((await client.list_tools()).tools))
            with scroll._fixture("text-fixture") as target:
                hwnd=target["hwnd"]
                tid,pid=win32process.GetWindowThreadProcessId(hwnd)
                assert pid==target["pid"]
                user=ct.WinDLL("user32")
                layout=user.GetKeyboardLayout
                layout.argtypes=[ct.c_ulong]
                layout.restype=ct.c_void_p
                old=layout(tid)
                key=(await call("bind",**target))["binding"]
                try:
                    data=await call("inspect_controls",binding=key)
                    children={x["control_id"]: x["hwnd"] for x in data["controls"]}
                    assert set(children)==set(range(101,108))
                    support=await call("window_support",binding=key)
                    assert support["read_only"] and support["candidate_only"] and support["background"]
                    assert not support["verified_actions"] and "plan" not in support
                    append={row["child_hwnd"] for row in support["controls"] if "text.append" in row["actions"]}
                    assert {children[cid] for cid in (101,103,104)} <= append
                    assert not append.intersection({children[106],children[107]})
                    print("Window triage recognized candidates without authorizing them")
                    diagnosis=await call("window_diagnose",binding=key)
                    assert diagnosis["uia"]["ok"] and diagnosis["read_only"] and not diagnosis["captured"]
                    assert not diagnosis["reads_text"] and diagnosis["native_candidate_count"]>0
                    before=await call("snapshot",binding=key,max_width=840)
                    assert isinstance(before,bytes)
                    wgc_before=await call("snapshot",binding=key,max_width=840,backend="wgc")
                    assert isinstance(wgc_before,bytes),wgc_before
                    for cid in (101,103,104):
                        sample="中文直接输入，测试🌟"
                        preview=await call("text_preview",binding=key,text=sample,child_hwnd=children[cid])
                        assert "plan" in preview and not preview["uses_ime"],preview.get("error")
                        result=await call("window_apply",plan=preview["plan"])
                        assert result.get("verified") and result["prefix_preserved"],result
                        assert sample not in str(result)
                        assert layout(tid)==old
                        assert not (await call("window_apply",plan=preview["plan"]))["ok"]
                        print(result["class_name"],"verified, input layout unchanged",result.get("concurrency",{}))
                    after=await call("snapshot",binding=key,max_width=840)
                    assert isinstance(after,bytes) and after!=before
                    wgc_after=await call("snapshot",binding=key,max_width=840,backend="wgc")
                    assert isinstance(wgc_after,bytes) and wgc_after!=wgc_before, "WGC verification failed"
                    print("Bound-window PNG changed through PrintWindow and WGC, no images saved or emitted")
                    for cid in (105,106,107):
                        bad=await call("text_preview",binding=key,text="测试",child_hwnd=children[cid])
                        assert not bad["ok"] and "plan" not in bad
                    print("Selection/password/read-only refusals verified")
                finally:
                    await call("release",binding=key)


if __name__=="__main__":
    asyncio.run(asyncio.wait_for(verify(),timeout=60))
