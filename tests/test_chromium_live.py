"""Build an isolated renamed Electron sample, with a real app.asar and no receiver."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
import zipfile

from scripts.probe_electron_stock import _environment

_ROOT = Path(__file__).resolve().parents[1]
_FIXTURE = Path(__file__).with_name("chromium-packaged")
_RUNTIME = _ROOT / "build" / "electron-lab" / "electron-v41.0.0-win32-x64.zip"
_HASH = "2e69a07219b05b625b3a2631a3e025f2f7b9ddb7419c49f1a5623d04c0d74d91"
_RESEARCH = ("expand", "popup", "invoke-summary", "invoke-popup", "select", "add", "text", "scroll",
             "label", "nested")
_STRICT = ("strict-fold", "strict-scroll", "strict-text", "strict-existing", "strict-select", "stale-select")


class _Stop(Exception):
    pass


def _fixture_asar(selection=False):
    """Chromium Pickle header, followed by the three plain UTF-8 files."""
    files, data = {}, bytearray()
    names = ["package.json", "main.cjs", "index.html"]
    if selection:
        names.append("selection.js")
    for name in names:
        filename = "selection.html" if selection and name == "index.html" else name
        contents = (_FIXTURE / filename).read_bytes().replace(b"\r\n", b"\n")
        files[name] = {"offset": str(len(data)), "size": len(contents)}
        data.extend(contents)
    raw = json.dumps({"files": files}, separators=(",", ":")).encode("utf8")
    padded = raw + b"\0" * (-len(raw) % 4)
    header = struct.pack("<II", 4 + len(padded), len(raw)) + padded
    return struct.pack("<II", 4, len(header)) + header + data


@contextmanager
def packaged(selection=False):
    with tempfile.TemporaryDirectory(prefix="bcu-packaged-") as scratch:
        root = Path(scratch)
        with _RUNTIME.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != _HASH:
                raise _Stop("UNVERIFIED_ARCHIVE")
            stream.seek(0)
            with zipfile.ZipFile(stream) as archive:
                archive.extractall(root)
        exe = root / "ReadingPanel.exe"
        (root / "electron.exe").rename(exe)
        (root / "resources" / "app.asar").write_bytes(_fixture_asar(selection))
        yield exe


def _guard():
    script = (_ROOT / "scripts" / "probe_electron_stock.ps1").read_text("ascii")
    return script.split("# Windows UIAutomationCore.dll", 1)[0]


def _lab_script():
    shared = (_ROOT / "bcu" / "electron_native.cs").read_text("ascii")
    code = (_FIXTURE / "lab.cs").read_text("ascii")
    worker = (_FIXTURE / "lab.ps1").read_text("ascii")
    return _guard() + "\nAdd-Type -TypeDefinition @'\n" + shared + "\n" + code + "\n'@\n" + worker


def _strict_script():
    from bcu import chromium
    script = chromium._script(_guard().replace("PrivateStockGuard", "ElectronGuard"))
    script = script.replace("[Console]::In.ReadToEnd()", "[IO.File]::ReadAllText($env:STOCK_REQUEST)")
    script = script.replace("::Start($target,$owner)", "::Start($target,$owner,$env:STOCK_DESKTOP)")
    return script.replace("[Console]::Write((", "[IO.File]::WriteAllText($env:STOCK_RESULT,(")


@contextmanager
def _target_observer(name, pid, hwnd, env, launch):
    """GetGUIThreadInfo is desktop-local. Measure the real private thread on its own desktop."""
    from unittest.mock import patch
    from bcu.control_native import NativeControls
    from bcu.scroll import _Stop as GuardError
    import win32api
    import win32event as we
    import win32process

    tid, owner = win32process.GetWindowThreadProcessId(hwnd)
    if owner != pid:
        raise _Stop("PRIVATE_PROCESS_CHANGED")
    names = ("ready", "request", "reply", "failed", "stop")
    events = {key: we.CreateEvent(None, key in ("failed", "stop"), False, name + key)
              for key in names}
    target_env = dict(env, STOCK_PID=str(pid), STOCK_HWND=str(hwnd), STOCK_DESKTOP=name)
    ps = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    code = _guard() + (_FIXTURE / "observe.ps1").read_text("ascii")
    probe, _ = launch(ps, ["-NoLogo", "-NoProfile", "-NonInteractive", "-MTA", "-Command", code], target_env)
    original = NativeControls._focus_state
    measurements = [0]

    def read(self, thread):
        if thread != tid:
            return original(self, thread)
        we.SetEvent(events["request"])
        if (we.WaitForSingleObject(events["reply"], 500) != 0
                or we.WaitForSingleObject(events["failed"], 0) == 0
                or we.WaitForSingleObject(probe, 0) == 0):
            raise GuardError("PRIVATE_FOCUS_GUARD_FAILED")
        # PrivateStockGuard only acknowledges if both active and focused HWNDs
        # are zero, the PID still matches, and no focus/activation event occurred.
        measurements[0] += 1
        return None, None

    try:
        if we.WaitForSingleObject(events["ready"], 5000) != 0:
            raise _Stop("PRIVATE_OBSERVER_START_FAILED")
        with patch.object(NativeControls, "_focus_state", read):
            yield measurements
        if we.WaitForSingleObject(events["failed"], 0) == 0:
            raise _Stop("PRIVATE_FOCUS_GUARD_FAILED")
    finally:
        we.SetEvent(events["stop"])
        we.WaitForSingleObject(probe, 2000)
        for event in events.values():
            event.Close()


def _policy_case(runtime, case, hwnd, pid, folder, call):
    from unittest.mock import patch
    from bcu import chromium as mod, scroll, live, desktop
    root = {"hwnd": hwnd, "pid": pid, "birth": scroll._process_birth(pid),
            "window_class": "Chrome_WidgetWin_1", "image": str(runtime)}
    mod._check_host(root)
    phases = []

    def invoke(request):
        report = call(request["phase"], request)
        phases.append({k: report.get(k) for k in (
            "ok", "error", "attempted", "auto_focus", "keyboard_focus_changed",
            "activation_changed", "focus_events", "foreground_events", "before", "after"
        )})
        return report

    plans = live.WindowPlans()
    binding = desktop.bind_window(hwnd, pid)
    if not binding["ok"]:
        return binding
    token = binding["binding"]
    try:
        with patch.object(mod, "_invoke", side_effect=invoke):
            listing = desktop._with_binding(token, lambda w: mod.inspect_chromium(w.hwnd, w.pid, 80))
        if not listing.get("ok"):
            raise scroll._Stop(listing["error"])
        action, uid, params = {
            "strict-fold": ("chromium.expand", "summary-target", {"expanded": True}),
            "strict-scroll": ("chromium.scroll", "reading-body", {"lines": 1}),
            "strict-text": ("chromium.append", "notes-input", {"text": "后台中文🌟"}),
            "strict-existing": ("chromium.append", "notes-old", {"text": "后台中文🌟"}),
            "strict-select": ("chromium.select", "part-one", {}),
            "stale-select": ("chromium.select", "part-one", {}),
        }[case]
        matches = [row for row in listing["nodes"] if row["id_hash"] == hashlib.sha256(uid.encode()).hexdigest()]
        if len(matches) != 1 or not matches[0]["unique_in_view"]:
            return {"ok": False, "error": "NO_UNIQUE_SAMPLE", "phases": phases}
        target = matches[0]
        archive = runtime.parent / "resources" / "app.asar"
        with runtime.open("rb") as stream:
            signature = hashlib.file_digest(stream, "sha256").hexdigest()
        rule = dict(action=action, rule="panel", window_class=root["window_class"],
                    executable=str(runtime), exe_sha256=signature, archive="resources/app.asar",
                    archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(), entry="index.html",
                    role=target["role"], automation_id=uid, selector=target["selector"])
        if case == "strict-fold":
            rule.update(parent_id="summary-parent", panel_id="nested-panel", caption="Extra details")
        if action == "chromium.select":
            rule.update(parent_id="section-list", from_id="intro")
        rules = [rule]
        if case == "stale-select":
            second = next(row for row in listing["nodes"]
                          if row["id_hash"] == hashlib.sha256(b"part-two").hexdigest())
            rules.append({**rule, "rule": "other", "automation_id": "part-two", "selector": second["selector"]})
        local = folder / "rules.json"
        local.write_text(json.dumps({"version": 1, "rules": rules}), encoding="ascii")
        params["rule"] = "panel"
        outcomes = []
        with (patch.dict(os.environ, BCU_CHROMIUM_RULES=str(local), BCU_WINDOW_ACTIONS=action),
              patch.object(mod, "_invoke", side_effect=invoke)):
            for _ in range(2 if case in ("strict-fold", "strict-scroll") else 1):
                preview = plans.preview(token, action, params)
                if not preview.get("ok") or not preview.get("plan"):
                    raise scroll._Stop(preview.get("error", "MISSING_PLAN"))
                if case == "strict-existing":
                    return {"ok": False, "error": "NONEMPTY_PREVIEW_UNEXPECTED", "phases": phases}
                if case == "stale-select":
                    # A different user-approved operation on this synthetic list
                    # changes its state while the original plan is still pending.
                    competing = live.WindowPlans()
                    other = competing.preview(token, action, {"rule": "other"})
                    if not other.get("plan") or not competing.apply(other["plan"]).get("verified"):
                        raise scroll._Stop("CONTROL_CHANGE_FAILED")
                    old = plans.apply(preview["plan"])
                    stale = (old.get("error") in ("SELECTION_CHANGED", "PREVIEW_STALE")
                             and old.get("outcome_unknown") is False and phases[-1]["attempted"] is False)
                    return {"ok": stale, "operation": case, "error": old.get("error"),
                            "window_plans": True, "phases": phases}
                result = plans.apply(preview["plan"])
                if not result.get("ok"):
                    raise scroll._Stop(result["error"])
                if plans.apply(preview["plan"]).get("error") != "INVALID_OR_EXPIRED_PLAN":
                    raise scroll._Stop("REPLAY_NOT_BLOCKED")
                outcomes.append(result)
                if case == "strict-fold":
                    params["expanded"] = False
                elif case == "strict-scroll":
                    params["lines"] = -1
        return {"ok": True, "operation": case, "results": outcomes, "phases": phases,
                "window_plans": True, "replay_rejected": True}
    except scroll._Stop as exc:
        expected = (case == "strict-existing" and str(exc) == "END_POSITION_UNAVAILABLE"
                    and all(step["attempted"] is False for step in phases))
        return {"ok": expected, "operation": case, "error": str(exc), "phases": phases}
    finally:
        plans.release(token)


def _isolated(runtime, action, folder, passive=False):
    import win32api
    import win32con
    import win32event
    import win32gui
    import win32job
    import win32process
    import win32service

    def active():
        value = win32service.OpenInputDesktop(0, False, win32con.DESKTOP_READOBJECTS)
        try:
            return win32service.GetUserObjectInformation(value, win32con.UOI_NAME)
        finally:
            value.CloseDesktop()

    station = win32service.GetProcessWindowStation()
    if win32service.GetUserObjectInformation(station, win32con.UOI_NAME).lower() != "winsta0":
        raise _Stop("INTERACTIVE_SESSION_REQUIRED")
    original = active()
    name = "StockElectron" + uuid.uuid4().hex
    flags = (win32con.DESKTOP_ENUMERATE | win32con.DESKTOP_READOBJECTS |
             win32con.DESKTOP_CREATEWINDOW | win32con.DESKTOP_WRITEOBJECTS |
             win32con.DESKTOP_CREATEMENU)
    desk = win32service.CreateDesktop(name, 0, flags, None)
    processes = []
    lab_pids = set()
    samples = 0
    env = _environment(folder)

    def verify():
        nonlocal samples
        samples += 1
        if original == name or active() != original:
            raise _Stop("INPUT_DESKTOP_CHANGED")
        foreground = win32gui.GetForegroundWindow()
        if foreground and win32process.GetWindowThreadProcessId(foreground)[1] in lab_pids:
            raise _Stop("LAB_PROCESS_BECAME_FOREGROUND")

    def launch(exe, args, environment):
        verify()
        si = win32process.STARTUPINFO()
        si.lpDesktop = "WinSta0\\" + name
        child, thread, pid, _ = win32process.CreateProcess(
            str(exe), subprocess.list2cmdline([str(exe), *args]), None, None, False,
            win32con.CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW,
            environment, str(folder), si)
        processes.append(child)
        lab_pids.add(pid)
        try:
            try:
                win32job.AssignProcessToJobObject(job, child)
            except BaseException:
                win32process.TerminateProcess(child, 1)
                raise
            verify()
            win32process.ResumeThread(thread)
            return child, pid
        finally:
            win32api.CloseHandle(thread)

    def discover(pid):
        matches = []
        try:
            windows = desk.EnumDesktopWindows()
        except win32api.error:
            # An empty desktop can report a failed enumeration before the first
            # top-level window is created. Never enumerate the input desktop.
            if win32service.GetUserObjectInformation(desk, win32con.UOI_NAME) != name:
                raise _Stop("PRIVATE_DESKTOP_UNAVAILABLE")
            return []
        for hwnd in windows:
            try:
                if (win32process.GetWindowThreadProcessId(hwnd)[1] == pid and win32gui.IsWindowVisible(hwnd)
                        and not win32gui.GetWindow(hwnd, win32con.GW_OWNER)
                        and win32gui.GetClassName(hwnd) == "Chrome_WidgetWin_1"):
                    matches.append(int(hwnd))
            except win32api.error:
                pass
        return matches

    def phase(phase_name, request=None):
        verify()
        if discover(pid) != [hwnd] or win32event.WaitForSingleObject(sample, 0) == 0:
            raise _Stop("PRIVATE_TARGET_CHANGED")
        result_file = folder / "phase.json"
        result_file.unlink(missing_ok=True)
        psenv = dict(env, STOCK_PID=str(pid), STOCK_HWND=str(hwnd), STOCK_DESKTOP=name,
                     STOCK_RESULT=str(result_file),
                     STOCK_ACTION=action, STOCK_PHASE=phase_name)
        ps = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if request is not None:
            job_request = folder / "request.json"
            job_request.write_text(json.dumps(request), encoding="ascii")
            psenv["STOCK_REQUEST"] = str(job_request)
            script = _strict_script()
        else:
            script = _lab_script()
        worker, _ = launch(ps, ["-NoLogo", "-NoProfile", "-NonInteractive", "-MTA", "-Command", script], psenv)
        end = time.monotonic() + 12
        while win32event.WaitForSingleObject(worker, 40) != 0:
            verify()
            if time.monotonic() >= end:
                stage = json.loads(result_file.read_bytes()).get("stage", "") if result_file.is_file() else ""
                if stage not in {"isolation", "root", "tree", "roles", "pattern", "read",
                                 "action", "submitted", "verify", "verified"}:
                    stage = "startup"
                raise _Stop("PRIVATE_UIA_TIMEOUT_" + stage.upper())
        verify()
        if (win32process.GetExitCodeProcess(worker) != 0 or not result_file.is_file()
                or result_file.stat().st_size > 8192):
            raise _Stop("PRIVATE_UIA_FAILED")
        return json.loads(result_file.read_bytes())

    try:
        job = win32job.CreateJobObject(None, name + "Job")
        try:
            limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
            limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
            profile = folder / "profile"
            profile.mkdir()
            app_env = dict(env, ELECTRON_STOCK_PROFILE=str(profile), ELECTRON_STOCK_DESKTOP=name)
            sample, pid = launch(runtime, [], app_env)
            end = time.monotonic() + 12
            while True:
                verify()
                if win32event.WaitForSingleObject(sample, 40) == 0:
                    raise _Stop("PRIVATE_SAMPLE_FAILED")
                matches = discover(pid)
                if len(matches) == 1:
                    hwnd = matches[0]
                    break
                if time.monotonic() > end:
                    raise _Stop("PRIVATE_WINDOW_NOT_FOUND")
            time.sleep(0.7)
            if action in _STRICT:
                with _target_observer(name, pid, hwnd, env, launch) as checks:
                    result = _policy_case(runtime, action, hwnd, pid, folder, phase)
                return {**result, "input_desktop_checks": samples, "private_focus_checks": checks[0]}
            first = phase("passive" if passive else "apply")
            result = {"operation": action, "ok": first.get("ok") is True,
                      "apply": first, "input_desktop_checks": samples}
            if not passive and first.get("attempted"):
                second = phase("verify")
                result.update(readback=second, input_desktop_checks=samples,
                              ok=(first.get("ok") is True and second.get("ok") is True
                                  and first.get("before")==0 and first.get("after")==1
                                  and second.get("before")==second.get("after")==1))
            return result
        finally:
            try:
                win32job.TerminateJobObject(job, 0)
                for handle in processes:
                    win32event.WaitForSingleObject(handle, 2000)
                    win32api.CloseHandle(handle)
            finally:
                win32api.CloseHandle(job)
    finally:
        desk.CloseDesktop()


def probe(actions, *, passive=False, selection=False):
    if sys.platform != "win32" or any(action not in (*_RESEARCH, *_STRICT) for action in actions):
        raise _Stop("FIXED_LOCAL_PROBES_ONLY")
    if passive and any(action in _STRICT for action in actions):
        raise _Stop("PASSIVE_ONLY")
    with packaged(selection) as exe:
        results = []
        for action in actions:
            with tempfile.TemporaryDirectory(prefix="bcu-packaged-profile-") as scratch:
                results.append(_isolated(exe, action, Path(scratch), passive))
        return results


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_TEST_CHROMIUM") == "1",
                     "Opt in to the private packaged-Electron desktop test.")
class PackagedWindowPlans(unittest.TestCase):
    def assert_isolated(self, report):
        self.assertTrue(report["ok"], report)
        self.assertGreater(report["input_desktop_checks"], 5)
        self.assertGreater(report["private_focus_checks"], 1)
        for phase in report["phases"]:
            self.assertIs(phase["auto_focus"], False)
            self.assertIs(phase["activation_changed"], False)
            self.assertIs(phase["keyboard_focus_changed"], False)
            self.assertEqual(phase["focus_events"], 0)
            self.assertEqual(phase["foreground_events"], 0)
        for done in report.get("results", []):
            self.assertTrue(report["window_plans"] and report["replay_rejected"])
            self.assertTrue(done["verified"] and done["independent_readback"])
            self.assertEqual(done["concurrency"]["target_foreground_events"], 0)
            self.assertEqual(done["concurrency"]["target_focus_events"], 0)
            self.assertEqual(done["concurrency"]["target_thread_changes"], 0)

    def test_disclosure_scroll_text_and_protected_selection(self):
        cases = probe(["strict-fold", "strict-scroll", "strict-text", "strict-existing"])
        for row in cases:
            self.assert_isolated(row)
        fold, scroll, text, existing = cases
        self.assertEqual([v["after"] for v in fold["results"]], [1, 0])
        self.assertGreater(scroll["results"][0]["after"], 0)
        self.assertEqual(scroll["results"][1]["after"], 0)
        self.assertEqual(text["results"][0]["after"], 6)
        self.assertEqual(existing["error"], "END_POSITION_UNAVAILABLE")
        self.assertTrue(all(row["attempted"] is False for row in existing["phases"]))

    def test_audited_selection_and_stale_plan(self):
        first, stale = probe(["strict-select", "stale-select"], selection=True)
        self.assert_isolated(first)
        self.assert_isolated(stale)
        self.assertEqual(first["results"][0]["scope"], "audited_selection_package_only")
        self.assertEqual(first["results"][0]["after"], 1)
        self.assertIn(stale["error"], ("SELECTION_CHANGED", "PREVIEW_STALE"))
        self.assertIs(stale["phases"][-1]["attempted"], False)


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_TEST_CHROMIUM_RESEARCH") == "1",
                     "Additional private negative controls; no ordinary windows.")
class IsolatedNegativeControls(unittest.TestCase):
    def test_default_controls_move_logical_focus(self):
        for row in probe(["expand", "popup", "select", "add"]):
            self.assertFalse(row["ok"])
            self.assertTrue(row["apply"]["logical_change"])
            self.assertTrue(row["readback"]["focus_before"])
            self.assertEqual(row["apply"]["foreground_events"], 0)
            self.assertFalse(row["apply"]["win32_focus_changed"])


if __name__ == "__main__":
    unittest.main()
