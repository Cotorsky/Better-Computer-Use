$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class ElectronGuard {
    [StructLayout(LayoutKind.Sequential)]
    struct GuiInfo {
        public int Size, Flags;
        public IntPtr Active, Focus, Capture, Menu, Move, Caret;
        public int Left, Top, Right, Bottom;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Msg {
        public IntPtr Window;
        public uint Message;
        public UIntPtr WParam;
        public IntPtr LParam;
        public uint Time;
        public int X, Y;
        public uint Private;
    }
    delegate void Observer(IntPtr hook, uint evt, IntPtr hwnd, int obj, int child, uint tid, uint time);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(uint tid);
    [DllImport("user32.dll")] static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);
    [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr desk);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)]
    static extern bool GetUserObjectInformation(IntPtr h, int index, StringBuilder s, int bytes, out int size);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint tid, ref GuiInfo info);
    [DllImport("user32.dll")] static extern bool PeekMessage(out Msg msg, IntPtr hwnd, uint first, uint last, uint remove);
    [DllImport("user32.dll")] static extern IntPtr SetWinEventHook(uint first, uint last, IntPtr module,
        Observer observer, uint pid, uint tid, uint flags);
    [DllImport("user32.dll")] static extern bool UnhookWinEvent(IntPtr hook);
    static readonly Observer callback = Observe;
    static IntPtr foregroundHook, focusHook, target;
    static string desktop;

    static IntPtr originalForeground;
    static uint owner, thread;
    static GuiInfo baseline;
    public static int FocusEvents, ForegroundEvents, Checks;
    public static bool InitiallyActive, ActiveChanged, FocusChanged, ForegroundChanged;
    static string Name(IntPtr h) {
        int size;
        var buf = new StringBuilder(256);
        if (h == IntPtr.Zero || !GetUserObjectInformation(h, 2, buf, 512, out size)) throw new Exception();
        return buf.ToString();
    }
    static void Observe(IntPtr hook, uint e, IntPtr h, int obj, int child, uint tid, uint time) {
        if (e == 3) ForegroundEvents++;
        if (e == 0x8005) FocusEvents++;
    }
    static GuiInfo Status() {
        var result = new GuiInfo();
        result.Size = Marshal.SizeOf(typeof(GuiInfo));
        if (!GetGUIThreadInfo(thread, ref result)) throw new Exception();
        return result;
    }
    static void Isolation() {
        uint pid;
        var input = OpenInputDesktop(0, false, 1);
        try {
            if (Name(input)!=desktop || Name(GetThreadDesktop(GetCurrentThreadId())) != desktop
                || Name(GetThreadDesktop(thread)) != desktop
                || GetWindowThreadProcessId(target, out pid) != thread || pid != owner) throw new Exception();
        } finally { if (input != IntPtr.Zero) CloseDesktop(input); }
    }
    public static void Start(IntPtr hwnd, uint pid) {
        target = hwnd; owner = pid; originalForeground = GetForegroundWindow();
        desktop = Name(GetThreadDesktop(GetCurrentThreadId()));
        uint fgpid;
        if ((originalForeground == IntPtr.Zero || GetWindowThreadProcessId(originalForeground,out fgpid)==0 || fgpid==pid)) throw new Exception();
        uint actual;
        thread = GetWindowThreadProcessId(hwnd, out actual);
        if (thread == 0 || actual != owner) throw new Exception();
        Isolation();
        baseline = Status();
        InitiallyActive = baseline.Active != IntPtr.Zero || baseline.Focus != IntPtr.Zero || GetForegroundWindow() == target;
        foregroundHook = SetWinEventHook(3, 3, IntPtr.Zero, callback, pid, 0, 0);
        focusHook = SetWinEventHook(0x8005, 0x8005, IntPtr.Zero, callback, pid, 0, 0);
        if (focusHook == IntPtr.Zero || foregroundHook == IntPtr.Zero) throw new Exception();
    }
    public static bool Check() {
        Isolation();
        Msg msg;
        PeekMessage(out msg, IntPtr.Zero, 0x8000, 0xffff, 0);
        var state = Status();
        Checks++;
        ActiveChanged |= baseline.Active != state.Active || GetForegroundWindow() == target;
        ForegroundChanged |= GetForegroundWindow() != originalForeground;
        FocusChanged |= baseline.Focus != state.Focus;
        return !InitiallyActive && !ActiveChanged && !ForegroundChanged && !FocusChanged && FocusEvents == 0 && ForegroundEvents == 0;
    }
    public static void Stop() {
        if (focusHook != IntPtr.Zero) UnhookWinEvent(focusHook);
        if (foregroundHook != IntPtr.Zero) UnhookWinEvent(foregroundHook);
    }
}
'@
# BEGIN STRICT COM WORKER
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
$report = @{ok=$false; attempted=$false}
$owner = [uint32]$request.pid
$target = [IntPtr][long]$request.hwnd
function Confirm-BoundTarget {
    if (-not [ElectronGuard]::Check()) { throw 'FOCUS_GUARD' }
    $process = [Diagnostics.Process]::GetProcessById($owner)
    if ([string]$process.StartTime.ToFileTimeUtc() -cne $request.birth -or
        $process.MainModule.FileName -ine $request.executable) { throw 'BAD_TARGET' }
}
function Read-StrictState([bool]$verifyOnly) {
    $native.Prepare($target, $owner, $request.document, $request.action,
                    $request.automation_id, $request.selector, [string]$request.text,
                    [int]$request.lines, $verifyOnly)
}
try {
    [ElectronGuard]::Start($target,$owner)
    Confirm-BoundTarget
    $native = [ElectronNative.ClientSession]::new()
    $report.auto_focus = $native.AutoFocus
    if ($report.auto_focus) { throw 'AUTO_FOCUS_UNSAFE' }
    if ($request.phase -eq 'inspect') {
        $report.nodes = @($native.Inspect($target,$owner,[int]$request.limit))
        $report.truncated = $native.Truncated
    } elseif ($request.phase -eq 'verify') {
        Read-StrictState $true
        if ($native.Identity -cne $request.identity) { throw 'READBACK_MISMATCH' }
        $report.after = $native.Before
    } elseif ($request.phase -in @('preview','apply')) {
        Read-StrictState $false
        Confirm-BoundTarget
        $report.before = $native.Before
        if ($request.phase -eq 'preview') {
            $report.identity = $native.Identity
        } else {
            if ($native.Identity -cne $request.identity) { throw 'PREVIEW_STALE' }
            Read-StrictState $false
            if ($native.Identity -cne $request.identity) { throw 'PREVIEW_STALE' }
            Confirm-BoundTarget
            $report.attempted = $true
            $native.Commit($request.identity,[int]$request.lines)
            for ($i=0; $i -lt 20; $i++) {
                Start-Sleep -Milliseconds 25
                Confirm-BoundTarget
                if (-not $native.StillUnfocused()) {throw 'FOCUS_GUARD'}
            }
            $native.Verify([int]$request.lines)
            $report.after = $native.After
            $report.post_identity = $native.PostIdentity
        }
    } else { throw 'BAD_OPERATION' }
    Confirm-BoundTarget
    $report.ok = $true
} catch {
    $message = $_.Exception.GetBaseException().Message
    $report.error = if ($message -cmatch '^[A-Z_]{3,48}$') { $message } else { 'PROVIDER_REFUSED' }
    if ($native) { $report.stage = $native.Stage }
} finally {
    $report.initially_active = [ElectronGuard]::InitiallyActive
    $report.activation_changed = [ElectronGuard]::ActiveChanged
    $report.keyboard_focus_changed = [ElectronGuard]::FocusChanged
    $report.focus_events = [ElectronGuard]::FocusEvents
    $report.foreground_events = [ElectronGuard]::ForegroundEvents
    $report.checks = [ElectronGuard]::Checks
    [ElectronGuard]::Stop()
}
[Console]::Write(($report | ConvertTo-Json -Depth 5 -Compress))
