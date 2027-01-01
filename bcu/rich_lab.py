"""Own a private desktop and a job containing only a lab editor and fixed test clients."""
from contextlib import contextmanager
import json
import ctypes as ct
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import uuid

from .thirdparty import _environment


@contextmanager
def sample(kind="RICHEDIT50W", initial="normal"):
    import win32api
    import win32con
    import win32event
    import win32gui
    import win32job
    import win32process
    import win32service

    if kind not in ("RICHEDIT50W","RichEdit20W") or initial not in ("normal","readonly","middle","selection","empty","protected"):
        raise ValueError("Unexpected lab parameters")

    def close_desktop(handle):
        # A fixture callback can outlive its context. Detach the Python wrapper
        # before closing the native handle, so a reused handle cannot be closed twice.
        close = ct.WinDLL("user32",use_last_error=True).CloseDesktop
        close.argtypes = [ct.c_void_p]
        close.restype = ct.c_int
        if not close(handle.Detach()):
            raise ct.WinError(ct.get_last_error())

    def active():
        handle = win32service.OpenInputDesktop(0, False, win32con.DESKTOP_READOBJECTS)
        try:
            return win32service.GetUserObjectInformation(handle, win32con.UOI_NAME)
        finally:
            close_desktop(handle)

    original = active()
    name = "BcuRichLab" + uuid.uuid4().hex
    flags = (win32con.DESKTOP_ENUMERATE | win32con.DESKTOP_READOBJECTS |
             win32con.DESKTOP_CREATEWINDOW | win32con.DESKTOP_WRITEOBJECTS | win32con.DESKTOP_CREATEMENU)
    handles = []
    stats = {"input_desktop_checks": 0}

    def check():
        stats["input_desktop_checks"] += 1
        if original == name or active() != original:
            raise RuntimeError("INPUT_DESKTOP_CHANGED")

    def launch(exe, args, env):
        check()
        info = win32process.STARTUPINFO()
        info.lpDesktop = "WinSta0\\" + name
        proc, thread, pid, _ = win32process.CreateProcess(
            str(exe), subprocess.list2cmdline([str(exe), *args]), None, None, False,
            win32con.CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW, env, str(folder), info)
        handles.append(proc)
        try:
            try:
                win32job.AssignProcessToJobObject(job, proc)
            except BaseException:
                win32process.TerminateProcess(proc, 1)
                raise
            check()
            win32process.ResumeThread(thread)
        finally:
            win32api.CloseHandle(thread)
        return proc, pid

    def discover():
        check()
        try:
            windows = desk.EnumDesktopWindows()
        except win32api.error:
            if win32service.GetUserObjectInformation(desk, win32con.UOI_NAME) != name:
                raise RuntimeError("PRIVATE_DESKTOP_UNAVAILABLE")
            return []
        return [int(h) for h in windows if win32process.GetWindowThreadProcessId(h)[1] == pid
                and win32gui.IsWindowVisible(h) and win32gui.GetClassName(h) == "Static"]

    def probe(request, *, verify=False):
        if discover() != [hwnd] or win32event.WaitForSingleObject(proc,0) == 0:
            raise RuntimeError("PRIVATE_TARGET_CHANGED")
        output = folder / "report.json"
        output.unlink(missing_ok=True)
        config = folder / "request.json"
        config.write_text(json.dumps(dict(request, hwnd=hwnd, pid=pid, child=child,
                                           control_id=731,control_class=kind,birth=birth,
                                           rules_digest=digest)), encoding="ascii")
        psenv = dict(env, RICH_LAB_DESKTOP=name, RICH_LAB_REQUEST=str(config),
                     RICH_LAB_RESULT=str(output), BCU_RICH_RULES=str(policy_file))
        ps = Path(win32api.GetSystemDirectory()) / "WindowsPowerShell/v1.0/powershell.exe"
        script = richtext._script(verify=verify)
        worker, _ = launch(ps, ["-NoProfile","-NoLogo","-NonInteractive","-MTA","-Command",script], psenv)
        deadline = time.monotonic()+10
        while win32event.WaitForSingleObject(worker,40) != 0:
            check()
            if time.monotonic() > deadline:
                raise RuntimeError("PRIVATE_WORKER_TIMEOUT")
        check()
        if win32process.GetExitCodeProcess(worker) or not output.is_file() or output.stat().st_size>65536:
            raise RuntimeError("PRIVATE_WORKER_UNAVAILABLE")
        return json.loads(output.read_bytes())

    with tempfile.TemporaryDirectory(prefix="bcu-rich-") as tmp:
        folder = Path(tmp)
        env = _environment(folder)
        desk = win32service.CreateDesktop(name,0,flags,None)
        try:
            job = win32job.CreateJobObject(None,name + "Job")
            try:
                limits = win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation)
                limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,limits)
                proc, pid = launch(getattr(sys,"_base_executable",sys.executable),
                                   ["-I","-S","-B",str(Path(__file__).with_name("rich_sample.py")),kind,initial],env)
                deadline = time.monotonic()+6
                while True:
                    if win32event.WaitForSingleObject(proc,40) == 0:
                        raise RuntimeError("PRIVATE_SAMPLE_FAILED")
                    matches = discover()
                    if len(matches) == 1:
                        hwnd = matches[0]
                        child = win32gui.GetDlgItem(hwnd,731)
                        if not child or win32process.GetWindowThreadProcessId(child)[1] != pid:
                            raise RuntimeError("PRIVATE_CONTROL_MISSING")
                        break
                    if time.monotonic() > deadline:
                        raise RuntimeError("PRIVATE_WINDOW_MISSING")
                from . import richtext, scroll
                from .control_native import _image
                birth=scroll._process_birth(pid)
                image=_image(pid)
                rules = [dict(rule=action.split(".")[1], action=action, executable=image, window_class="Static",
                              control_class=kind, control_id=731) for action in sorted(richtext.RICH_ACTIONS | {"rich.find"})]
                policy_file = folder / "test-rules.json"
                policy_file.write_text(json.dumps({"version":1,"rules":rules}),encoding="ascii")
                _, digest=richtext._parse(policy_file.read_bytes())
                yield dict(hwnd=hwnd, pid=pid, child=child, probe=probe, stats=stats)
            finally:
                try:
                    win32job.TerminateJobObject(job,0)
                    for handle in handles:
                        win32event.WaitForSingleObject(handle,2000)
                        win32api.CloseHandle(handle)
                finally:
                    win32api.CloseHandle(job)
        finally:
                close_desktop(desk)


def verify_editor(kind):
    """Exercise the actual worker plus an independent, read-only UIA/Win32 client."""
    from . import richtext
    with sample(kind) as lab:
        events = {"foreground":0,"focus":0}

        def step(phase, **data):
            request = dict(phase=phase, control_id=731, control_class=kind, rules_digest=True, **data)
            report = lab["probe"](request)
            events["foreground"] += report.get("foreground_events",0)
            events["focus"] += report.get("focus_events",0)
            return richtext._response(report,request,"fixture-only")

        def submit(action,**data):
            preview = step("preview", action=action, **data)
            return step("apply",action=action,identity=preview["guard"]["identity"],**data)

        try:
            first = submit("rich.append",text="追加中文")
            found = step("find", action="rich.find", needle="Bold")
            if found.get("matches")!=1 or not found["match_bold"]:
                raise richtext._Stop("FIND_FAILED")
            selected = submit("rich.select",start=found["start"],end=found["end"],expect_text="Bold")
            independent = lab["probe"]({},verify=True)
            if not independent["ok"]:
                raise richtext._Stop("INDEPENDENT_READBACK_FAILED")
            end = first["after_units"]
            caret = submit("rich.select",start=end,end=end)
            second = submit("rich.append",text="续写")
            final = lab["probe"]({"again":True},verify=True)
            return {
                "ok":bool(final["ok"] and first["units"]==13 and end==17 and second["after_units"]==19
                          and selected["after_selection"]==[3,7] and caret["after_selection"]==[17,17]),
                "lengths":[first["units"],end,second["after_units"]],
                "selected":selected["after_selection"], "positioned":caret["after_selection"],
                "original_runs":first["format_runs"],"independent_after_select":independent,
                "independent_after_second_append":final,"events":events,**lab["stats"],
            }
        except richtext._Stop as exc:
            return {"ok":False,"error":str(exc),"events":events,**lab["stats"]}
