"""Targeted native Qt 6 UI Automation and a separate, non-input desktop self-test."""

import json
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from ._appfiles import configured_path
from .policy import denied
from . import thirdparty_rules as policy
from .thirdparty_rules import QT_ACTIONS, valid_qt

_OPERATIONS = ("toggle", "select", "scroll", "value")
_GATE = threading.Lock()


def _script(verify=False):
    worker = Path(__file__).with_name("thirdparty_worker.ps1").read_text("ascii")
    if verify:
        # Only the second read-only process sees the managed UIA verifier.
        reader = Path(__file__).with_name("thirdparty_lab.ps1").read_text("ascii")
        return worker.replace("# ISOLATED_VERIFICATION_ONLY", reader)
    return Path(__file__).with_name("thirdparty_com.ps1").read_text("ascii") + "\n" + worker


def _sample_request(action):
    kind, value, control_id, label = {
        "toggle": ("qt.check", True, "QCheckBox", "Show outline"),
        "select": ("qt.select", 2, "QListWidget", "Example 02"),
        "scroll": ("qt.scroll", 3, "QScrollArea.qt_scrollarea_vcontainer.QScrollBar", ""),
        "value": ("qt.append", "中文", "QLineEdit", ""),
    }[action]
    role, cls, field, _ = policy.SPECS[kind]
    selector = hashlib.sha256("\0".join(("Qt", role, cls, "QApplication.QWidget." + control_id)).encode()).hexdigest()
    rule = dict(action=kind, selector=selector, caption=label, items={"2":label}, rule="lab")
    return policy.request(rule, {"rule":"lab", field: value})


def _lab_allowlist(folder, action, image, window_class):
    """Rehearse the real policy schema only for the controller's disposable process."""
    sample = _sample_request(action)
    kind = sample["action"]
    role, widget_class = policy.SPECS[kind][:2]
    record = dict(rule="lab", action=kind, executable=image, window_class=window_class,
                  selector=sample["selector"], role=role, widget_class=widget_class,
                  client="CUIAutomation8", framework="Qt")
    if action == "toggle":
        record["caption"] = sample["label"]
    if action == "select":
        record["items"] = {str(sample["number"]): sample["label"]}
    path = folder / "synthetic-rules.json"
    path.write_bytes(json.dumps({"version": 1, "rules": [record]}).encode("ascii"))
    table, digest = policy.parse_rules(path.read_bytes())
    if table.get("lab") != record:
        raise _Stop("LAB_RULE_UNVERIFIED")
    return path, digest


class _Stop(Exception):
    pass


def _runtime():
    if not os.getenv("BCU_QT_RUNTIME"):
        raise _Stop("QT_LAB_NOT_CONFIGURED")
    base = configured_path("BCU_QT_RUNTIME").resolve(strict=True)
    if (not base.is_dir() or not (base / "PySide6" / "Qt6Widgets.dll").is_file()
            or not (base / "PySide6" / "QtWidgets.pyd").is_file()
            or not (base / "shiboken6" / "__init__.py").is_file()):
        raise _Stop("QT_RUNTIME_UNAVAILABLE")
    return base


def _environment(directory):
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "ProgramFiles",
                                       "ProgramFiles(x86)", "ProgramW6432", "OS", "PATHEXT",
                                       "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")
           if k in os.environ}
    env.update({k: str(directory) for k in ("TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")})
    env["PATH"] = str(Path(env["SystemRoot"]) / "System32")
    return env


def _phase_ready(result, phase):
    return (result.get("ok") is True and result.get("stage") == "verified"
            and (phase == "verify" or result.get("auto_focus") is False)
            and result.get("attempted") is (phase == "apply")
            and result.get("initially_active") is False
            and result.get("activation_changed") is False
            and result.get("keyboard_focus_changed") is False
            and result.get("focus_events") == result.get("foreground_events") == 0
            and result.get("checks", 0) >= 3
            and result.get("after") == result.get("desired"))


def _run(request):
    import win32api
    exe = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("QT_LAB_")}
    payload = json.dumps(request, allow_nan=False).encode("ascii")
    if len(payload) > 8192:
        raise _Stop("REQUEST_TOO_LARGE")
    process = subprocess.run(
        [str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-MTA", "-Command", _script()],
        input=payload, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        env=env, check=True, timeout=10)
    return json.loads(process.stdout.decode("utf-8-sig"))


def _validate_output(report):
    if not report.get("ok"):
        if report.get("activation_changed") or report.get("foreground_events"):
            raise _Stop("QT_TARGET_ACTIVATED")
        if report.get("foreground_changed"):
            raise _Stop("QT_FOREGROUND_CHANGED")
        if report.get("native_stage") == "caret":
            raise _Stop("QT_CARET_AT_END_REQUIRED")
        reason = report.get("error")
        raise _Stop(reason if reason in {"FOCUS_GUARD", "AUTO_FOCUS_UNSAFE", "BAD_TARGET",
                                         "PREVIEW_STALE", "READBACK_FAILED"} else "QT_PROVIDER_REFUSED")
    if (report.get("auto_focus") is not False or report.get("stage") != "verified"
            or report.get("initially_active") is not False or report.get("activation_changed") is not False
            or report.get("foreground_changed") is not False
            or report.get("keyboard_focus_changed") is not False
            or report.get("focus_events") != 0 or report.get("foreground_events") != 0
            or report.get("checks", 0) < 2):
        raise _Stop("QT_GUARD_FAILED")


def _authorized(root, action, params, guard):
    try:
        rules, digest = policy.rules()
    except (OSError, ValueError, RecursionError):
        raise _Stop("INVALID_QT_RULES") from None
    record = rules.get(params["rule"])
    if (not record or record["action"] != action or record["window_class"] != root["window_class"]
            or PureWindowsPath(record["executable"]) != PureWindowsPath(root["image"])):
        raise _Stop("QT_RULE_REQUIRED")
    try:
        payload = policy.request(record, params)
    except (KeyError, ValueError):
        raise _Stop("QT_OPTION_NOT_ALLOWED") from None
    # Tie the plan to the whole file, binding, request and pre-operation state.
    stamp = hashlib.sha256(json.dumps([root, digest, action, params], sort_keys=True).encode("ascii")).hexdigest()
    if guard is not None:
        if (type(guard) is not dict or set(guard) != {"stamp", "identity"}
                or stamp != guard["stamp"] or type(guard["identity"]) is not str
                or not re.fullmatch("[0-9a-f]{64}", guard["identity"])):
            raise _Stop("PREVIEW_STALE")
        payload["identity"] = guard["identity"]
    payload["rules_digest"] = digest
    return payload, stamp


def _monitor_result(d, result, prefix):
    """Take aggregate counters after the monitor's final event drain, on errors too."""
    from .scroll import _event_report
    data = _event_report(d)
    stats = data.get("concurrency", {})
    if result.get("ok") and (d.foreground_changes or stats.get("external_foreground_switches")):
        # The native worker checks the foreground throughout the operation.
        # Also reject fast switches back to the original window between its checks.
        result = {**denied(prefix + "_FOREGROUND_CHANGED"),
                  "outcome_unknown": bool(result.get("write_attempted"))}
    return {**result, **data, "foreground_changes_seen": d.foreground_changes,
            "focus_changes_seen": d.focus_changes}


def _scoped(hwnd, pid, limit, action=None, params=None, guard=None, bound_class=None):
    from .control_native import NativeControls
    if (any(type(v) is not int or not 0 < v < 0xFFFFFFFF for v in (hwnd, pid))
            or hwnd == 0xFFFF or type(limit) is not int or not 1 <= limit <= 160):
        return denied("INVALID_ARGUMENT")
    if sys.platform != "win32":
        return denied("WINDOWS_REQUIRED")
    if not _GATE.acquire(blocking=False):
        return denied("QT_BUSY")
    try:
        d = NativeControls()
        result = _guarded(d, hwnd, pid, limit, action, params, guard, bound_class)
        return _monitor_result(d, result, "QT")
    except Exception:
        return {**denied("QT_WORKER_UNAVAILABLE"), "outcome_unknown": guard is not None}
    finally:
        _GATE.release()


def _guarded(d, hwnd, pid, limit, action, params, guard, bound_class):
    from .scroll import _Stop as NativeStop
    possible_write = False
    try:
        root = d.root(hwnd, pid)
        if (not policy.qt_class(root["window_class"]) or
                (bound_class is not None and root["window_class"] != bound_class)):
            raise _Stop("EXPECTED_QT6_WINDOW")
        phase = "inspect" if not action else ("preview" if guard is None else "apply")
        request = dict(hwnd=hwnd, pid=pid, birth=root["birth"], phase=phase, limit=limit)
        if action:
            approved, stamp = _authorized(root, action, params, guard)
            request.update(approved)
        with d.watch(pid, hwnd) as check:
            if d.root(hwnd, pid) != root:
                raise _Stop("TARGET_CHANGED")
            request["start_foreground"] = d.background_only(pid)
            check()
            if d.foreground_changes or (d.concurrency or {}).get("external_foreground_switches"):
                raise _Stop("QT_FOREGROUND_CHANGED")
            possible_write = phase == "apply"
            report = _run(request)
            possible_write = possible_write and report.get("attempted") is not False
            check()
            if d.root(hwnd, pid) != root:
                raise _Stop("TARGET_CHANGED")
            _validate_output(report)
            common = dict(ok=True, client="CUIAutomation8", framework="Qt", auto_focus=False,
                          mode=phase, write_attempted=possible_write)
            if phase == "inspect":
                rows = report["nodes"]
                if not isinstance(rows, list) or len(rows) > limit:
                    raise _Stop("INVALID_QT_RESULT")
                nodes = []
                for item in rows:
                    pair = item["role"], item["widget_class"]
                    if (not any(pair == spec[:2] for spec in policy.SPECS.values())
                            or not re.fullmatch("[0-9a-f]{64}", item["selector"])):
                        raise _Stop("INVALID_QT_RESULT")
                    unique = sum(row["selector"] == item["selector"] for row in rows) == 1
                    nodes.append(dict(role=pair[0], widget_class=pair[1], selector=item["selector"],
                                      enabled=bool(item["enabled"]), offscreen=bool(item["offscreen"]),
                                      unique_in_view=unique and not report["truncated"]))
                return dict(common, nodes=nodes, truncated=bool(report["truncated"]),
                            window_class=root["window_class"])
            if (type(report["before"]) is not int or type(report["desired"]) is not int
                    or report["method"] != policy.SPECS[action][3]):
                raise _Stop("INVALID_QT_RESULT")
            details = dict(common, action=action, before=report["before"], requested=report["desired"],
                           method=report["method"], rule=params["rule"])
            if action == "qt.append":
                details["unit"] = "utf16_length"
            if phase == "preview":
                if (report["attempted"] is not False
                        or not re.fullmatch("[0-9a-f]{64}", report["identity"])):
                    raise _Stop("INVALID_QT_RESULT")
                return dict(details, guard={"stamp": stamp, "identity": report["identity"]})
            if report.get("after") != report["desired"]:
                raise _Stop("READBACK_FAILED")
            return dict(details, verified=True, after=report["after"],
                        changed=report["after"] != report["before"])
    except (_Stop, NativeStop) as exc:
        return {**denied(str(exc)), "outcome_unknown": possible_write}
    except subprocess.TimeoutExpired:
        return {**denied("QT_WORKER_TIMEOUT"), "outcome_unknown": possible_write}
    except Exception:
        return {**denied("QT_WORKER_UNAVAILABLE"), "outcome_unknown": possible_write}


def inspect_qt(hwnd: int, pid: int, limit: int = 60) -> dict:
    """Inspect bound Qt control identities without reading labels or editor contents."""
    return _scoped(hwnd, pid, limit)


def qt_action(window, action, params, guard=None):
    """Only a server-held preview guard can select the commit path."""
    if not valid_qt(action, params):
        return denied("INVALID_QT_ACTION")
    try:
        if params["rule"] not in policy.rules()[0]:
            return {**denied("QT_RULE_REQUIRED"), "outcome_unknown": False}
    except (OSError, ValueError, RecursionError):
        return {**denied("INVALID_QT_RULES"), "outcome_unknown": False}
    return _scoped(window.hwnd, window.pid, 160, action=action, params=params,
                   guard=guard, bound_class=window.class_name)


def _isolated(runtime, action, folder, passive=False, initial="normal"):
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
    name = "BcuQtLab" + uuid.uuid4().hex
    flags = (win32con.DESKTOP_ENUMERATE | win32con.DESKTOP_READOBJECTS |
             win32con.DESKTOP_CREATEWINDOW | win32con.DESKTOP_WRITEOBJECTS |
             win32con.DESKTOP_CREATEMENU)
    desk = win32service.CreateDesktop(name, 0, flags, None)
    processes = []
    samples = 0
    env = _environment(folder)

    def verify():
        nonlocal samples
        samples += 1
        if original == name or active() != original:
            raise _Stop("INPUT_DESKTOP_CHANGED")

    def launch(exe, args, environment):
        verify()
        si = win32process.STARTUPINFO()
        si.lpDesktop = "WinSta0\\" + name
        child, thread, pid, _ = win32process.CreateProcess(
            str(exe), subprocess.list2cmdline([str(exe), *args]), None, None, False,
            win32con.CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW,
            environment, str(folder), si)
        processes.append(child)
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
                        and re.fullmatch(r"Qt[A-Za-z0-9_]*QWindow[A-Za-z0-9_]*", win32gui.GetClassName(hwnd))):
                    matches.append(int(hwnd))
            except win32api.error:
                pass
        return matches

    def phase(phase_name, identity=""):
        from .scroll import _process_birth
        verify()
        if discover(pid) != [hwnd] or win32event.WaitForSingleObject(sample, 0) == 0:
            raise _Stop("PRIVATE_TARGET_CHANGED")
        result_file = folder / "phase.json"
        result_file.unlink(missing_ok=True)
        request_path = folder / "request.json"
        request_path.write_text(json.dumps(dict(_sample_request(action), hwnd=hwnd, pid=pid,
                                                rules_digest=rules_digest, birth=_process_birth(pid),
                                                phase=phase_name, identity=identity, limit=60)), encoding="ascii")
        psenv = dict(env, QT_LAB_REQUEST=str(request_path), QT_LAB_DESKTOP=name,
                     BCU_QT_RULES=str(rules_file),
                     QT_LAB_RESULT=str(result_file),
                     QT_LAB_ACTION=action, QT_LAB_PHASE=phase_name)
        ps = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        script = _script(verify=phase_name=="verify")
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
            sample, pid = launch(getattr(sys, "_base_executable", sys.executable),
                                 ["-I", "-S", "-B", str(Path(__file__).with_name("thirdparty_sample.py")),
                                  str(runtime), initial], env)
            end = time.monotonic() + 8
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
            time.sleep(0.2)
            from .control_native import _image
            rules_file, rules_digest = _lab_allowlist(folder, action, _image(pid), win32gui.GetClassName(hwnd))
            metadata = phase("inspect")
            expected_selector = _sample_request(action)["selector"]
            if (not metadata.get("ok") or metadata.get("auto_focus") is not False or metadata.get("truncated")
                    or sum(node["selector"] == expected_selector for node in metadata.get("nodes", [])) != 1):
                raise _Stop("SAMPLE_INSPECTION_FAILED")
            if passive:
                return metadata
            preview = phase("preview")
            identity = preview.pop("identity", "")
            if not preview.get("ok") or preview.get("auto_focus") is not False or not identity:
                return {"operation": action, "ok": False, "preview": preview,
                        "input_desktop_checks": samples}
            first = phase("apply", identity)
            result = {"operation": action, "ok": False, "apply": first, "input_desktop_checks": samples}
            if _phase_ready(first, "apply"):
                second = phase("verify")
                result.update(readback=second, input_desktop_checks=samples,
                              ok=(_phase_ready(second, "verify")
                                  and second["before"] == second["after"] == first["after"]
                                  and second["method"] == first["method"]))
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


def qt_probe(operation: str = "all") -> dict:
    """Developer self-test. No external HWND, process, command or sample input."""
    if type(operation) is not str or operation not in (*_OPERATIONS, "all"):
        return denied("UNSUPPORTED_QT_PROBE")
    if sys.platform != "win32":
        return denied("WINDOWS_REQUIRED")
    if not _GATE.acquire(blocking=False):
        return denied("QT_PROBE_BUSY")
    try:
        runtime = _runtime()
        results = []
        for item in (_OPERATIONS if operation == "all" else [operation]):
            with tempfile.TemporaryDirectory(prefix="bcu-qt-lab-") as temp:
                results.append(_isolated(runtime, item, Path(temp)))
        return {"ok": all(r["ok"] for r in results), "scope": "isolated_qt_fixture_only",
                "interactive_desktop_writes": False, "application_receiver": False,
                "operations": results}
    except _Stop as exc:
        return denied(str(exc))
    except Exception:
        return denied("QT_LAB_UNAVAILABLE")
    finally:
        _GATE.release()
