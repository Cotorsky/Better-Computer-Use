"""Fixed Blender worker. All project data and outputs stay inside the job directory."""

import json
import math
from pathlib import Path
import sys

import bpy


def save(path):
    if path.exists():
        raise RuntimeError("Unexpected existing worker output")
    result = bpy.ops.wm.save_as_mainfile(
        filepath=str(path), check_existing=True, relative_remap=False, copy=True
    )
    if result != {"FINISHED"}:
        raise RuntimeError("Save failed")


def load(path):
    result = bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    if result != {"FINISHED"}:
        raise RuntimeError("Load failed")


def run(folder, job):
    if not bpy.app.background or bpy.app.online_access:
        return {"ok": False, "error": "BACKGROUND_OFFLINE_REQUIRED"}
    version = bpy.app.version_string
    if job["mode"] == "fixture":
        bpy.ops.wm.read_factory_settings(use_empty=True)
        obj = bpy.data.objects.new("BCU Probe", None)
        bpy.context.scene.collection.objects.link(obj)
        save(folder / "source.blend")
        return {"ok": True, "version": version}

    load(folder / "source.blend")
    if bpy.data.libraries:
        return {"ok": False, "error": "LINKED_LIBRARIES_UNSUPPORTED"}
    name = job["object"]
    obj = bpy.data.objects.get(name)
    if obj is None:
        return {"ok": False, "error": "OBJECT_NOT_FOUND"}
    if obj.animation_data or obj.constraints or obj.override_library or any(obj.lock_location):
        return {"ok": False, "error": "NONSTATIC_OR_LOCKED_OBJECT"}
    before = list(obj.location)
    if not all(math.isfinite(n) for n in before):
        return {"ok": False, "error": "INVALID_SOURCE_LOCATION"}
    result = {"ok": True, "version": version, "before": before}
    if job["mode"] == "preview":
        return result
    if job["mode"] != "export":
        raise ValueError("Unknown mode")
    obj.location = job["location"]
    bpy.context.view_layer.update()
    output = folder / "result.blend"
    save(output)
    load(output)
    actual = list(bpy.data.objects[name].location)
    if not all(math.isclose(x, y, rel_tol=1e-6, abs_tol=1e-7)
               for x, y in zip(actual, job["location"], strict=True)):
        return {"ok": False, "error": "LOCATION_READBACK_FAILED"}
    return {**result, "verified_location": actual}


folder = Path(sys.argv[sys.argv.index("--") + 1])
job = json.loads((folder / "request.json").read_text(encoding="utf-8"))
with (folder / "response.json").open("x", encoding="utf-8") as stream:
    json.dump(run(folder, job), stream, allow_nan=False)
