"""Fixed synthetic workload on pre-existing windows. Reports counts only, no content."""
import argparse
import json
import os
import statistics
import time
from unittest.mock import patch
from bcu import desktop, live, scroll


def run(rounds):
    if not 1 <= rounds <= 24:
        raise ValueError("1..24 rounds")
    actions = {"scroll.up","scroll.down","list.select","text.append"}
    events = {}
    elapsed=[]
    completed=0
    failed=None
    with scroll._fixture("text-fixture") as sample, patch.dict(os.environ, BCU_WINDOW_ACTIONS=",".join(sorted(actions))):
        plans=live.WindowPlans()
        key=desktop.bind_window(**sample)["binding"]
        try:
            handles={x["control_id"]:x["hwnd"] for x in desktop.inspect_controls(key)["controls"]}
            for n in range(rounds):
                if failed:
                    break
                jobs=[("text.append",{"child_hwnd":handles[cid],"text":f"中文{n+1}。"}) for cid in (101,103,104)]
                jobs.extend([("list.select",{"child_hwnd":handles[102],"index":1+n%4}),
                             ("scroll.down",{"child_hwnd":handles[102],"lines":4}),
                             ("scroll.up",{"child_hwnd":handles[102],"lines":4})])
                for action,fields in jobs:
                    start=time.monotonic()
                    p=plans.preview(key,action,fields)
                    a=plans.apply(p["plan"]) if "plan" in p else None
                    elapsed.append((time.monotonic()-start)*1000)
                    for item in (p.get("preview",p),a or {}):
                        for k,v in item.get("concurrency",{}).items():
                            if type(v) is int:events[k]=events.get(k,0)+v
                    if not a or not a.get("verified"):
                        out=a or p
                        failed={"stage":"apply" if a else "preview","action":action,
                                "reason":out.get("error"),"unknown":out.get("outcome_unknown",False)}
                        break
                    completed+=1
        finally:
            plans.release(key)
    return dict(rounds=rounds,completed=completed,planned=6*rounds,stop=failed,
                median_ms=round(statistics.median(elapsed),2),max_ms=round(max(elapsed),2),events=events)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--rounds",type=int,default=4)
    args=parser.parse_args()
    report=run(args.rounds)
    print(json.dumps(report))
    if report["stop"]:raise SystemExit(1)
