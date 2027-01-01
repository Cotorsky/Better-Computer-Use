"""Opt-in offline Notepad++ test. Only a pinned, freshly extracted portable copy."""
import hashlib
from contextlib import contextmanager
import ctypes as ct
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import sysconfig
import tempfile
import time
import unittest
import zipfile


_SHA256 = "cbcefa34677e10fe6dd19802f7d6b3b9860cd6de62afeaae7680e09c51b47779"
_SAMPLE = "".join(f"sample {i:03d}\n" for i in range(128))
_ADDITION = "中文验证🌟"


def _prepare(folder, archive):
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != _SHA256:
            raise RuntimeError("OFFICIAL_PORTABLE_ARCHIVE_REQUIRED")
        stream.seek(0)
        with zipfile.ZipFile(stream) as package:
            for name in ("notepad++.exe", "doLocalConf.xml", "disableNppAutoUpdate.xml",
                         "langs.model.xml", "stylers.model.xml"):
                (folder / name).write_bytes(package.read(name))
    (folder / "sample.txt").write_bytes(_SAMPLE.encode("utf-8-sig"))


def _child(name, purelib):
    import site
    site.addsitedir(purelib)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _isolated_shell_fixture import _isolated
    import win32api
    import win32con
    import win32event
    import win32gui as gui
    import win32process
    from bcu import desktop, editor

    if not _isolated(name):
        return {"error": "ISOLATION_UNAVAILABLE"}
    root = Path.cwd()
    exe = root / "notepad++.exe"
    original = root / "sample.txt"
    if original.read_bytes() != _SAMPLE.encode("utf-8-sig"):
        return {"error": "MISSING_SYNTHETIC_SAMPLE"}
    os.environ["BCU_EDITOR_EXE"] = str(exe)
    startup = win32process.STARTUPINFO()
    startup.lpDesktop = "WinSta0\\" + name
    args = [str(exe), "-multiInst", "-nosession", "-noPlugin", str(original)]
    process, thread, pid, _ = win32process.CreateProcess(
        str(exe), subprocess.list2cmdline(args), None, None, False,
        win32con.CREATE_NO_WINDOW, None, str(root), startup,
    )
    thread.Close()

    def matches(hwnd, cls):
        return (gui.IsWindowVisible(hwnd) and gui.GetClassName(hwnd) == cls
                and win32process.GetWindowThreadProcessId(hwnd)[1] == pid)

    try:
        until = time.monotonic() + 10
        while time.monotonic() < until:
            frames, controls = [], []
            gui.EnumWindows(lambda win, _: (frames.append(win) if matches(win, "Notepad++")
                                            else None) or True, None)
            if len(frames) == 1:
                gui.EnumChildWindows(frames[0], lambda win, _: (
                    controls.append(win) if matches(win, "Scintilla") else None
                ) or True, None)
                if len(controls) == 1:
                    break
            time.sleep(0.08)
        else:
            return {"error": "FIXTURE_NOT_READY", "frames": len(frames), "controls": len(controls)}
        time.sleep(0.4)
        hwnd, child = frames[0], controls[0]
        window = desktop._identity(hwnd)
        if not window or window.pid != pid or not _isolated(name):
            return {"error": "FIXTURE_IDENTITY_FAILED"}
        initial_layout = win32api.GetKeyboardLayout(window.tid)
        # Input-only GetForegroundWindow is null on the private desktop. The
        # parent observes the actual input desktop; here observe only our PID.
        class FixtureEditor(editor._Editor):
            @contextmanager
            def watch(self, owner_pid, control):
                from bcu import scroll
                tid, actual = self.owner(control)
                if (actual != pid or owner_pid != pid or control != child or self.foreground()
                        or not _isolated(name)):
                    raise scroll._Stop("PRIVATE_DESKTOP_REQUIRED")
                initial = self._focus_state(tid)
                callback_type = ct.WINFUNCTYPE(None, scroll._P, scroll._U, scroll._P,
                                             scroll._I, scroll._I, scroll._U, scroll._U)

                @callback_type
                def on_focus(hook, event, node, obj, index, *_):
                    self._event(event, node, obj, index)

                install = scroll._bind(self.user, "SetWinEventHook", scroll._P,
                                       scroll._U, scroll._U, scroll._P, callback_type,
                                       scroll._U, scroll._U, scroll._U)
                handle = install(scroll._FOCUS, scroll._FOCUS, None, on_focus, pid, 0, 0)
                if not handle:
                    raise scroll._Stop("NO_PRIVATE_FOCUS_MONITOR")

                def check():
                    gui.PumpWaitingMessages()
                    if self.foreground() or not _isolated(name):
                        raise scroll._Stop("ISOLATION_LOST")
                    if self.focus_changes or self._focus_state(tid) != initial:
                        raise scroll._Stop("PRIVATE_EDITOR_FOCUS_CHANGED")

                try:
                    check()
                    yield check
                    check()
                finally:
                    scroll._bind(self.user, "UnhookWinEvent", scroll._I, scroll._P)(handle)

        # This monkeypatch lives only in the disposable isolated child.
        editor._Editor = FixtureEditor
        result = editor.editor_status(window, child)
        if not result.get("ok"):
            return {"error": "STATUS_REJECTED", "status": result}
        start = result["state"]
        if (start["characters"] != len(_SAMPLE) or start["lines"] != 129
                or start["max_first_line"] < 10):
            return {"error": "UNEXPECTED_SAMPLE", "status": start}

        reports = []
        actions = [
            ("editor.scroll", {"first_line": 10}),
            ("editor.select", {"start": len(_SAMPLE), "end": len(_SAMPLE)}),
            ("editor.append", {"text": _ADDITION}),
            ("editor.select", {"start": len(_SAMPLE), "end": len(_SAMPLE) + len(_ADDITION)}),
        ]
        for action, parameters in actions:
            if not _isolated(name) or not matches(hwnd, "Notepad++") or not matches(child, "Scintilla"):
                return {"error": "FIXTURE_CHANGED"}
            params = {"child_hwnd": child, **parameters}
            preview = editor.editor_action(window, action, params)
            if not preview.get("ok"):
                return {"error": "PREVIEW_REJECTED", "action": action,
                        "status": preview, "completed": reports}
            operation = editor.editor_action(window, action, params, preview["guard"])
            if not initial_layout or win32api.GetKeyboardLayout(window.tid) != initial_layout:
                return {"error": "EDITOR_LAYOUT_CHANGED"}
            if not operation.get("verified"):
                return {"error": "ACTION_UNVERIFIED", "action": action,
                        "status": operation, "completed": reports}
            reports.append({
                "action": action, "first": operation["after"]["first_line"],
                "caret": operation["after"]["caret"], "anchor": operation["after"]["anchor"],
                "bytes": operation["after"]["byte_length"],
                "focus": operation["focus_changes_seen"],
                "foreground": operation["foreground_changes_seen"],
            })
        return {"ok": True, "completed": reports, "editor_layout_unchanged": True,
                "disk_unchanged": original.read_bytes() == _SAMPLE.encode("utf-8-sig")}
    finally:
        # Close only our fresh portable instance by its creation handle and wait
        # for the mapped executable to be released before removing the sandbox.
        if win32event.WaitForSingleObject(process, 0) != win32event.WAIT_OBJECT_0:
            win32process.TerminateProcess(process, 0)
            if win32event.WaitForSingleObject(process, 3000) != win32event.WAIT_OBJECT_0:
                raise RuntimeError("EDITOR_EXIT_TIMEOUT")
        process.Close()


def _private_run(folder):
    import win32api
    import win32con
    import win32event
    import win32job
    import win32process
    import win32service

    def active():
        handle = win32service.OpenInputDesktop(0, False, win32con.DESKTOP_READOBJECTS)
        try:
            return win32service.GetUserObjectInformation(handle, win32con.UOI_NAME)
        finally:
            handle.CloseDesktop()

    original = active()
    name = "BCU-test-" + secrets.token_hex(16)
    rights = (win32con.DESKTOP_CREATEWINDOW | win32con.DESKTOP_CREATEMENU
              | win32con.DESKTOP_READOBJECTS | win32con.DESKTOP_WRITEOBJECTS
              | win32con.DESKTOP_ENUMERATE | win32con.DESKTOP_HOOKCONTROL)
    desktop = win32service.CreateDesktop(name, 0, rights, None)
    try:
        startup = win32process.STARTUPINFO()
        startup.lpDesktop = "WinSta0\\" + name
        command = [sys._base_executable, "-I", "-S", str(Path(__file__).resolve()),
                   "--child", name, sysconfig.get_path("purelib")]
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "ProgramFiles",
                                         "ProgramFiles(x86)", "PROCESSOR_ARCHITECTURE", "OS")
               if k in os.environ}
        env["PATH"] = str(Path(env["SystemRoot"]) / "System32")
        for key in ("APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME", "TEMP", "TMP"):
            env[key] = str(folder)
        job = win32job.CreateJobObject(None, name + "-job")
        try:
            info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
            info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
            proc, thread, _, _ = win32process.CreateProcess(
                sys._base_executable, subprocess.list2cmdline(command), None, None, False,
                win32con.CREATE_SUSPENDED | win32con.CREATE_NO_WINDOW, env, str(folder), startup,
            )
            try:
                try:
                    win32job.AssignProcessToJobObject(job, proc)
                except BaseException:
                    win32process.TerminateProcess(proc, 1)
                    raise
                if active() != original or original == name:
                    raise RuntimeError("DESKTOP_CHANGED")
                win32process.ResumeThread(thread)
                until = time.monotonic() + 22
                while win32event.WaitForSingleObject(proc, 50) != win32event.WAIT_OBJECT_0:
                    if time.monotonic() > until or active() != original:
                        raise RuntimeError("TIMEOUT_OR_DESKTOP_CHANGED")
                if active() != original or win32process.GetExitCodeProcess(proc):
                    raise RuntimeError("PRIVATE_PROCESS_FAILED")
            finally:
                thread.Close()
                proc.Close()
        finally:
            try:
                win32job.TerminateJobObject(job, 0)
                for _ in range(50):
                    if not win32job.QueryInformationJobObject(
                            job, win32job.JobObjectBasicAccountingInformation)["ActiveProcesses"]:
                        break
                    time.sleep(0.05)
            finally:
                win32api.CloseHandle(job)
    finally:
        desktop.CloseDesktop()


@contextmanager
def _temporary_copy():
    tmp = tempfile.TemporaryDirectory(prefix="bcu-editor-")
    try:
        yield Path(tmp.name)
    finally:
        for attempt in range(20):
            try:
                tmp.cleanup()
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.1)


def run():
    from concurrent.futures import ThreadPoolExecutor
    from bcu.explorer import _Guard
    from bcu.scroll import _Desktop
    import win32api

    with _temporary_copy() as folder:
        _prepare(folder, Path(os.environ["BCU_TEST_EDITOR_ZIP"]))
        guard = _Guard(0)
        try:
            observer = _Desktop()
            focus = observer._focus_state(0)
            input_tid = observer.owner(guard.initial)[0]
            layout = win32api.GetKeyboardLayout(input_tid)
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(_private_run, folder)
                while not future.done():
                    guard.check()
                    if observer._focus_state(0) != focus:
                        raise RuntimeError("INPUT_FOCUS_CHANGED")
                    time.sleep(0.025)
                future.result()
            guard.check()
            if observer._focus_state(0) != focus:
                raise RuntimeError("INPUT_FOCUS_CHANGED")
            if not layout or win32api.GetKeyboardLayout(input_tid) != layout:
                raise RuntimeError("INPUT_LAYOUT_CHANGED")
            data = json.loads((folder / "report.json").read_bytes())
            data["foreground_events"] = guard.changes
            data["input_layout_unchanged"] = True
            return data
        finally:
            guard.close()


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("BCU_TEST_EDITOR_ZIP"),
                     "Requires the exact official portable ZIP and an isolated non-input desktop.")
class RealEditorTests(unittest.TestCase):
    def test_portable_instance_only(self):
        result = run()
        self.assertTrue(result.get("ok"), result)
        self.assertTrue(result["disk_unchanged"])
        self.assertTrue(result["input_layout_unchanged"])
        self.assertTrue(result["editor_layout_unchanged"])
        self.assertEqual(result["foreground_events"], 0)
        self.assertEqual(len(result["completed"]), 4)
        self.assertEqual(result["completed"][0]["first"], 10)
        self.assertEqual(result["completed"][2]["bytes"], len((_SAMPLE + _ADDITION).encode()))
        self.assertEqual(result["completed"][3]["anchor"], len(_SAMPLE))
        self.assertEqual(result["completed"][3]["caret"], len(_SAMPLE + _ADDITION))
        for step in result["completed"]:
            self.assertEqual((step["focus"], step["foreground"]), (0, 0))


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--child":
    try:
        report = _child(sys.argv[2], sys.argv[3])
    except Exception as exc:
        report = {"error": type(exc).__name__, "line": exc.__traceback__.tb_next.tb_lineno}
    with Path("report.json").open("x", encoding="utf-8") as out:
        json.dump(report, out)
