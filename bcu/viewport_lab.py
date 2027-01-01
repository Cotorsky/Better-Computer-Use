"""Fixed, offline developer samples only. No installed application paths or handles accepted."""

from contextlib import contextmanager
import ctypes as ct
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from unittest.mock import patch
from zipfile import ZipFile

from . import viewport
from . import viewport_rules as policy
from .control_native import _image
from .scroll import _Stop, _process_birth
from .thirdparty import _environment

_ARCHIVE_SHA256 = "2e69a07219b05b625b3a2631a3e025f2f7b9ddb7419c49f1a5623d04c0d74d91"


def _wpf(folder,env,mode):
    dotnet = Path(os.environ["SystemRoot"])/"Microsoft.NET/Framework64/v4.0.30319"
    output = folder/"ViewportReader.exe"
    refs = ["PresentationCore","PresentationFramework","WindowsBase"]
    refs = [str(dotnet/"WPF"/(name+".dll")) for name in refs] + [str(dotnet/"System.Xaml.dll")]
    subprocess.run([str(dotnet/"csc.exe"),"/nologo","/target:winexe","/out:"+str(output),
                    *("/reference:"+path for path in refs),str(Path(__file__).with_name("viewport_sample.cs"))],
                   cwd=folder,env=env,check=True,capture_output=True,timeout=20,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    return output, [mode]


def _electron(folder,env,mode):
    # Fresh executable and isolated user data. No framework packages or executables
    # are distributed. Only the audited upstream development archive is accepted.
    zipfile=Path(__file__).resolve().parents[1]/"build/electron-lab/electron-v41.0.0-win32-x64.zip"
    with zipfile.open("rb") as file:
        if hashlib.file_digest(file,"sha256").hexdigest()!=_ARCHIVE_SHA256:
            raise RuntimeError("UNVERIFIED_ELECTRON_LAB")
    runtime=folder/"runtime"
    runtime.mkdir()
    output=runtime/"ViewportReader.exe"
    with ZipFile(zipfile) as archive:
        for entry in archive.infolist():
            if entry.filename=="electron.exe":
                with archive.open(entry) as data, output.open("xb") as stream:
                    shutil.copyfileobj(data,stream)
            else:
                archive.extract(entry,runtime)
    profile=folder/"profile"
    profile.mkdir()
    env["VIEWPORT_PROFILE"]=str(profile)
    app=folder/"fixture.cjs"
    app.write_text("""
const { app, BrowserWindow } = require("electron");
const path = require("node:path");
app.setPath("userData", process.env.VIEWPORT_PROFILE);
app.disableHardwareAcceleration();
let view;
app.whenReady().then(async () => {
  view = new BrowserWindow({show:false,skipTaskbar:true,width:680,height:520,
    webPreferences:{nodeIntegration:false,contextIsolation:true,sandbox:true,spellcheck:false}});
  view.setMenu(null);
  await view.loadFile(path.join(__dirname, "index.html"));
  view.showInactive();
  setTimeout(() => app.quit(), 60000);
});
""",encoding="ascii")
    identifier = '' if mode=="anonymous" else 'id="notes"'
    lines = "<br>".join("Line "+str(n) for n in range(60))
    (folder/"index.html").write_text(
        """<!doctype html><html><head><meta charset="utf-8"><title>Reader</title>
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; form-action 'none'">
        </head><body>""" + '<div '+identifier+' role="region" aria-label="Reading pane" '
        + 'style="overflow-y:scroll;height:150px;line-height:20px" tabindex="0">'
        +lines+"</div>"+('<iframe title="Nested" srcdoc="Nested"></iframe>' if mode=="multi" else "")
        +"</body></html>",encoding="ascii")
    return output,["--disable-background-networking",str(app)]


@contextmanager
def sample(kind="wpf", mode="normal"):
    import win32api
    import win32con
    import win32event
    import win32gui
    import win32job
    import win32process
    import win32service

    if (kind,mode) not in {("wpf","normal"),("wpf","password"),("wpf","duplicate"),
                           ("electron","normal"),("electron","anonymous"),("electron","multi")}:
        raise ValueError("Unsupported private fixture")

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
    name = "BcuViewportLab" + uuid.uuid4().hex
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
                and win32gui.IsWindowVisible(h) and not win32gui.GetWindow(h,win32con.GW_OWNER)
                and policy.compatible(win32gui.GetClassName(h),framework)]

    def invoke(request):
        if discover()!=[hwnd] or win32event.WaitForSingleObject(proc,0)==0:
            raise RuntimeError("PRIVATE_TARGET_CHANGED")
        output=folder/"report.json"
        output.unlink(missing_ok=True)
        config=folder/"request.json"
        config.write_text(json.dumps(request,allow_nan=False),encoding="ascii")
        psenv=dict(env,VIEWPORT_LAB_DESKTOP=name,VIEWPORT_LAB_REQUEST=str(config),
                   VIEWPORT_LAB_RESULT=str(output),BCU_VIEWPORT_RULES=str(policy_file))
        ps=Path(win32api.GetSystemDirectory())/"WindowsPowerShell/v1.0/powershell.exe"
        worker,_=launch(ps,["-NoLogo","-NoProfile","-NonInteractive","-MTA","-Command",viewport._script()],psenv)
        deadline=time.monotonic()+14
        while win32event.WaitForSingleObject(worker,40)!=0:
            check()
            if time.monotonic()>deadline:
                raise RuntimeError("PRIVATE_WORKER_TIMEOUT")
        check()
        if win32process.GetExitCodeProcess(worker) or not output.is_file() or output.stat().st_size>196608:
            raise RuntimeError("PRIVATE_WORKER_UNAVAILABLE")
        result=json.loads(output.read_bytes())
        phases.append({key:result.get(key) for key in (
            "ok","error","stage","checks","auto_focus","attempted","before","after","focus_scope","document_marker",
            "activation_changed","keyboard_focus_changed","focus_events","foreground_events")})
        return result

    with tempfile.TemporaryDirectory(prefix="bcu-viewport-") as temp:
        folder=Path(temp)
        env=_environment(folder)
        framework="WPF" if kind=="wpf" else "Chrome"
        exe,args=(_wpf if kind=="wpf" else _electron)(folder,env,mode)
        phases=[]
        policy_file=folder/"viewport_rules.json"
        desk = win32service.CreateDesktop(name,0,flags,None)
        try:
            job = win32job.CreateJobObject(None,name + "Job")
            try:
                limits = win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation)
                limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,limits)
                proc,pid=launch(exe,args,env)
                deadline=time.monotonic()+12
                while True:
                    if win32event.WaitForSingleObject(proc,40)==0:
                        raise RuntimeError("PRIVATE_SAMPLE_FAILED")
                    matches=discover()
                    if len(matches)==1:
                        hwnd=matches[0]
                        break
                    if time.monotonic()>deadline:
                        raise RuntimeError("PRIVATE_WINDOW_MISSING")
                time.sleep(0.55)
                image=_image(pid)
                if Path(image)!=exe:
                    raise RuntimeError("UNEXPECTED_IMAGE")
                root=dict(hwnd=hwnd,pid=pid,birth=_process_birth(pid),image=image,
                          window_class=win32gui.GetClassName(hwnd))
                yield root,invoke,policy_file,stats,phases
            finally:
                try:
                    win32job.TerminateJobObject(job,0)
                    for handle in handles:
                        win32event.WaitForSingleObject(handle,2000)
                        win32api.CloseHandle(handle)
                    for _ in range(60):
                        if not win32job.QueryInformationJobObject(job,win32job.JobObjectBasicAccountingInformation)["ActiveProcesses"]:
                            break
                        time.sleep(.05)
                finally:
                    win32api.CloseHandle(job)
        finally:
            close_desktop(desk)


def verify(kind,mode="normal"):
    with sample(kind,mode) as (root,invoke,policy_file,stats,phases):
        result={"kind":kind,"mode":mode,"ok":False,"phases":phases}
        try:
            inventory=viewport._perform(root,None,None,160,invoke)
            result["providers"]=inventory["providers"]
            if mode in {"password","multi","duplicate"}:
                return {**result,"error":"READ_ONLY_NEGATIVE_CASE","nodes":inventory["nodes"],**stats}
            matches=[r for r in inventory["nodes"] if r["eligible"] and
                     r["role"]==("List" if kind=="wpf" else "Group")]
            if len(matches)!=1:
                return {**result,"error":"NO_UNIQUE_CANDIDATE","nodes":inventory["nodes"],**stats}
            target=matches[0]
            result["anchor"]=target["anchor"]
            rule={"rule":"reader","action":"viewport.scroll","executable":root["image"],
                  "window_class":root["window_class"],"exe_sha256":inventory["exe_sha256"],
                  "client":"CUIAutomation8","framework":target["framework"],
                  "selector":target["selector"],"role":target["role"]}
            policy_file.write_text(json.dumps({"version":1,"rules":[rule]}),encoding="ascii")
            positions=[target["percent"]]
            with patch.dict(os.environ,BCU_VIEWPORT_RULES=str(policy_file)):
                for direction in (1,-1):
                    params={"rule":"reader","lines":direction}
                    preview=viewport._perform(root,params,None,256,invoke)
                    done=viewport._perform(root,params,preview["guard"],256,invoke)
                    positions.append(done["after"])
            return {**result,**stats,"positions":positions,"ok":positions[0]<positions[1]>positions[2]}
        except _Stop as exc:
            return {**result,**stats,"error":str(exc)}


def run():
    rows=[verify("wpf"),verify("electron")]
    return {"scope":"isolated_windows_only","results":rows,"ok":all(r["ok"] for r in rows)}
