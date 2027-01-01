"""Two independent stdio clients compete on one owned, off-screen sample. No target arguments."""
from __future__ import annotations

import asyncio
from collections import Counter
from contextlib import AsyncExitStack
import json
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
if "--installed" not in sys.argv:
    sys.path.insert(0,str(ROOT))
from bcu import scroll


async def race(rounds=3,installed=False):
    if type(rounds) is not int or not 1<=rounds<=15:
        raise ValueError("1..15 rounds")
    if installed:
        sys.path.insert(0,str(ROOT/"scripts"))
        from bcu_profile import read_service
        cfg=read_service()
        if cfg["env"].get("BCU_PROFILE")!="plugin":
            raise RuntimeError("Expected plugin")
        params=StdioServerParameters(command=cfg["command"],args=cfg["args"],env=cfg["env"])
    else:
        params=StdioServerParameters(command=sys.executable,args=["-B","-m","bcu.server"],cwd=str(ROOT),
                 env={"BCU_WINDOW_ACTIONS":"text.append","BCU_CAPTURE":"0","BCU_ALLOW_ACTIONS":""})
    async def call(s,name,**kwargs):
        r=await s.call_tool("bcu_"+name,kwargs)
        return json.loads(r.content[0].text)
    pending=Counter()
    signals=Counter()
    appended=0
    initial=None
    with scroll._fixture("text-fixture") as sample:
        async with AsyncExitStack() as stack:
            clients=[]
            for _ in range(2):
                streams=await stack.enter_async_context(stdio_client(params))
                s=await stack.enter_async_context(ClientSession(*streams))
                await s.initialize()
                caps=await call(s,"capabilities")
                assert not caps["global_input"] and "text.append" in caps["enabled_window_actions"]
                b=await call(s,"bind",**sample)
                assert b["window"]["pid"]==sample["pid"] and b["window"]["hwnd"]==sample["hwnd"]
                assert b["window"]["class_name"]=="BCU.TextProbe."+str(sample["pid"])
                clients.append((s,b["binding"]))
                stack.push_async_callback(call,s,"release",binding=b["binding"])
            tree=await call(clients[0][0],"inspect_controls",binding=clients[0][1])
            child,=[row["hwnd"] for row in tree["controls"] if row["control_id"]==101 and row["class_name"]=="Edit"]
            for _ in range(rounds):
                plans=[]
                # Preview sequentially so that only the two writes are in contention.
                for s,key in clients:
                    plan=await call(s,"text_preview",binding=key,child_hwnd=child,text="并发🌟")
                    assert "plan" in plan and not plan["uses_ime"],plan
                    assert plan["preview"]["append_units"]==4
                    size=plan["preview"]["before_units"]
                    if initial is None: initial=size
                    assert size==initial+appended
                    plans.append(plan["plan"])
                result=await asyncio.gather(*(call(s,"window_apply",plan=t) for (s,_),t in zip(clients,plans)))
                good=[r for r in result if r.get("ok") and r.get("verified")]
                bad=[r for r in result if not r.get("ok")]
                assert len(good)==len(bad)==1,result
                assert good[0]["prefix_preserved"] and good[0]["after_units"]==size+4
                stats=good[0]["concurrency"]
                for field,value in stats.items():
                    if type(value) is int: signals[field]+=value
                assert not any(stats[k] for k in ("unknown_events","target_focus_events","target_foreground_events",
                                                "target_thread_changes","blocked_by"))
                assert bad[0].get("outcome_unknown") is False,bad
                assert bad[0]["error"] in ("TARGET_BUSY","TEXT_PREVIEW_STALE"),bad
                pending[bad[0]["error"]]+=1
                for (s,_),plan in zip(clients,plans):
                    replay=await call(s,"window_apply",plan=plan)
                    assert replay.get("error")=="INVALID_OR_EXPIRED_PLAN"
                appended+=4
            s,key=clients[0]
            final=await call(s,"text_preview",binding=key,child_hwnd=child,text="并发🌟")
            assert final["preview"]["before_units"]==initial+appended
    return dict(rounds=rounds,unique_writes=rounds,conflicts=dict(pending),replays_denied=2*rounds,
                duplicate_writes=0,added_utf16_units=appended,observations=dict(signals))


if __name__=="__main__":
    import argparse
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--installed",action="store_true")
    ap.add_argument("--rounds",type=int,default=3)
    args=ap.parse_args()
    print(json.dumps(asyncio.run(asyncio.wait_for(race(args.rounds,args.installed),120))))
