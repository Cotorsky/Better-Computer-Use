$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class QtGuard {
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
    static bool privateLab;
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
        if (e == 3) {
            uint process;
            if (GetWindowThreadProcessId(h, out process) == 0 || process == owner) ForegroundEvents++;
            else if (!privateLab && h != originalForeground) ForegroundChanged = true;
        }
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
            if ((Name(input)==desktop) == privateLab || Name(GetThreadDesktop(GetCurrentThreadId())) != desktop
                || Name(GetThreadDesktop(thread)) != desktop
                || GetWindowThreadProcessId(target, out pid) != thread || pid != owner) throw new Exception();
        } finally { if (input != IntPtr.Zero) CloseDesktop(input); }
    }
    public static void Start(IntPtr hwnd, uint pid, string name, IntPtr expectedForeground) {
        privateLab = !String.IsNullOrEmpty(name);
        if (privateLab && !System.Text.RegularExpressions.Regex.IsMatch(name, "^BcuQtLab[0-9a-f]{32}$")) throw new Exception();
        target = hwnd; owner = pid; originalForeground = GetForegroundWindow();
        if (!privateLab && originalForeground != expectedForeground) {
            ForegroundChanged = true;
            throw new InvalidOperationException();
        }
        desktop = privateLab ? name : Name(GetThreadDesktop(GetCurrentThreadId()));
        uint fgpid;
        if (!privateLab && (originalForeground == IntPtr.Zero || GetWindowThreadProcessId(originalForeground,out fgpid)==0 || fgpid==pid)) throw new Exception();
        uint actual;
        thread = GetWindowThreadProcessId(hwnd, out actual);
        if (thread == 0 || actual != owner) throw new Exception();
        Isolation();
        baseline = Status();
        InitiallyActive = baseline.Active != IntPtr.Zero || baseline.Focus != IntPtr.Zero || GetForegroundWindow() == target;
        foregroundHook = SetWinEventHook(3, 3, IntPtr.Zero, callback, privateLab ? pid : 0, 0, 0);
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
        ForegroundChanged |= !privateLab && GetForegroundWindow() != originalForeground;
        FocusChanged |= baseline.Focus != state.Focus;
        return !InitiallyActive && !ActiveChanged && !ForegroundChanged && !FocusChanged && FocusEvents == 0 && ForegroundEvents == 0;
    }
    public static void Stop() {
        if (focusHook != IntPtr.Zero) UnhookWinEvent(focusHook);
        if (foregroundHook != IntPtr.Zero) UnhookWinEvent(foregroundHook);
    }
}
'@
$lab = -not [string]::IsNullOrEmpty($env:QT_LAB_DESKTOP)
$report = @{ok=$false; attempted=$false; stage='isolation'}
function Mark-Stage([string]$stage) {
    $report.stage = $stage
    if ($lab) {
        [IO.File]::WriteAllText($env:QT_LAB_RESULT, ($report | ConvertTo-Json -Compress -Depth 5))
    }
}
function Confirm-Target {
    if (-not [QtGuard]::Check()) { throw 'FOCUS_GUARD' }
    if ([string]([Diagnostics.Process]::GetProcessById($owner).StartTime.ToFileTimeUtc()) -ne $req.birth) {
        throw 'BAD_TARGET'
    }
}
try {
    $req = if ($lab) { [IO.File]::ReadAllText($env:QT_LAB_REQUEST) | ConvertFrom-Json }
           else { [Console]::In.ReadToEnd() | ConvertFrom-Json }
    $handle = [IntPtr][long]$req.hwnd
    $owner = [uint32]$req.pid
    $phase = $req.phase
    [QtGuard]::Start($handle, $owner, [string]$env:QT_LAB_DESKTOP,[IntPtr][long]$req.start_foreground)
    Confirm-Target
    if ($phase -eq 'verify' -and $lab) {
        # ISOLATED_VERIFICATION_ONLY
    } else {
        Mark-Stage 'root'
        $native = [BcuQt.Native]::new()
        $report.default_auto_focus = $native.DefaultAutoFocus
        $report.auto_focus = $native.AutoFocus
        if ($report.auto_focus) { throw 'AUTO_FOCUS_UNSAFE' }
        if ($phase -eq 'inspect') {
            $report.nodes = @($native.Inspect($handle,$owner,[int]$req.limit))
            $report.truncated = $native.Truncated
        } elseif ($phase -in @('preview','apply')) {
            Mark-Stage 'pattern'
            $native.Prepare($handle,$owner,$req.action,$req.selector,[string]$req.label,
                            [int]$req.number,[string]$req.suffix)
            $report.before = $native.Before
            $report.desired = $native.Desired
            $report.method = $req.method
            Confirm-Target
            if ($phase -eq 'preview') {
                $report.identity = $native.Identity
            } else {
                if ($native.Identity -cne $req.identity) { throw 'PREVIEW_STALE' }
                if ($native.Before -ne $native.Desired) {
                    $native.Prepare($handle,$owner,$req.action,$req.selector,[string]$req.label,
                                    [int]$req.number,[string]$req.suffix)
                    if ($native.Identity -cne $req.identity) { throw 'PREVIEW_STALE' }
                    $digest = (Get-FileHash -LiteralPath $env:BCU_QT_RULES -Algorithm SHA256).Hash
                    if ($digest -ne $req.rules_digest) { throw 'PREVIEW_STALE' }
                    Confirm-Target
                    $report.attempted = $true
                    Mark-Stage 'submitted'
                    $native.Commit([string]$req.identity)
                    Mark-Stage 'verify'
                    for ($i=0; $i -lt 16; $i++) {
                        Start-Sleep -Milliseconds 20
                        Confirm-Target
                    }
                }
                if (-not $native.Verified()) { throw 'READBACK_FAILED' }
                $report.after = $native.Desired
            }
        } else { throw 'BAD_PHASE' }
    }
    Confirm-Target
    if ($phase -in @('verify','apply') -and $report.after -ne $report.desired) { throw 'READBACK_FAILED' }
    $report.stage = 'verified'
    $report.ok = $true
} catch {
    if ($null -ne $native) { $report.native_stage = $native.Stage }
    $report.error = if ($_.Exception.Message -cmatch '^[A-Z_]{3,48}$') { $_.Exception.Message } else { 'PROBE_UNAVAILABLE' }
} finally {
    $report.initially_active = [QtGuard]::InitiallyActive
    $report.activation_changed = [QtGuard]::ActiveChanged
    $report.foreground_changed = [QtGuard]::ForegroundChanged
    $report.keyboard_focus_changed = [QtGuard]::FocusChanged
    $report.focus_events = [QtGuard]::FocusEvents
    $report.foreground_events = [QtGuard]::ForegroundEvents
    $report.checks = [QtGuard]::Checks
    [QtGuard]::Stop()
}
$out = $report | ConvertTo-Json -Depth 6 -Compress
if ($lab) { [IO.File]::WriteAllText($env:QT_LAB_RESULT, $out, [Text.UTF8Encoding]::new($false)) }
else { [Console]::Write($out) }
