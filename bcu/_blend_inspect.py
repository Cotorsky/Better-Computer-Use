"""Runs only in Blender's Python runtime."""
import json
import sys

import bpy

path = sys.argv[sys.argv.index("--") + 1]
report = {"version": bpy.app.version_string}
with bpy.data.libraries.load(path, link=False) as (source, destination):
    for kind in ("scenes", "collections", "objects", "materials", "cameras"):
        names = getattr(source, kind)
        report[kind] = {"count": len(names), "names": sorted(names)[:100]}
print("BCU_DATA=" + json.dumps(report, ensure_ascii=True))
