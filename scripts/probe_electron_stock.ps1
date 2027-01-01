# Developer probe only. This file must never act on the input desktop.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
trap {
    [IO.File]::WriteAllText($env:STOCK_RESULT, (@{ok=$false; stage='startup'; error='PRIVATE_WORKER_FAILED'; line=[int]$_.InvocationInfo.ScriptLineNumber} | ConvertTo-Json -Compress))
    exit 0
}
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class PrivateStockGuard {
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
    static uint owner, thread;
    static GuiInfo baseline;
    public static int FocusEvents, ForegroundEvents, Checks;
    public static bool InitiallyActive, ActiveChanged, FocusChanged;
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
            if (Name(input) == desktop || Name(GetThreadDesktop(GetCurrentThreadId())) != desktop
                || Name(GetThreadDesktop(thread)) != desktop
                || GetWindowThreadProcessId(target, out pid) != thread || pid != owner) throw new Exception();
        } finally { if (input != IntPtr.Zero) CloseDesktop(input); }
    }
    public static void Start(IntPtr hwnd, uint pid, string name) {
        if (!System.Text.RegularExpressions.Regex.IsMatch(name, "^StockElectron[0-9a-f]{32}$")) throw new Exception();
        target = hwnd; desktop = name; owner = pid;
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
        FocusChanged |= baseline.Focus != state.Focus;
        return !InitiallyActive && !ActiveChanged && !FocusChanged && FocusEvents == 0 && ForegroundEvents == 0;
    }
    public static void Stop() {
        if (focusHook != IntPtr.Zero) UnhookWinEvent(focusHook);
        if (foregroundHook != IntPtr.Zero) UnhookWinEvent(foregroundHook);
    }
}
'@

# Windows UIAutomationCore.dll type-library interfaces. Reserved members retain
# COM vtable positions; they are never called. Only fixed pattern calls are exposed.
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
namespace ElectronStock {
    [ComImport, Guid("E22AD333-B25F-460C-83D0-0581107395C9")] class CUIAutomation8 {}
    [ComImport, Guid("34723AFF-0C9D-49D0-9896-7AB52DF8CD8A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Client {
        void Reserved3(); void Reserved4(); void Reserved5();
        Element FromHandle(IntPtr hwnd);
        void Reserved7(); void Reserved8(); void Reserved9(); void Reserved10(); void Reserved11(); void Reserved12(); void Reserved13();
        void Reserved14(); void Reserved15(); void Reserved16(); void Reserved17(); void Reserved18(); void Reserved19(); void Reserved20();
        [return: MarshalAs(UnmanagedType.IUnknown)] object TrueCondition();
        void Reserved22(); void Reserved23(); void Reserved24(); void Reserved25(); void Reserved26(); void Reserved27();
        void Reserved28(); void Reserved29(); void Reserved30(); void Reserved31(); void Reserved32(); void Reserved33();
        void Reserved34(); void Reserved35(); void Reserved36(); void Reserved37(); void Reserved38(); void Reserved39();
        void Reserved40(); void Reserved41(); void Reserved42(); void Reserved43(); void Reserved44(); void Reserved45();
        void Reserved46(); void Reserved47(); void Reserved48(); void Reserved49(); void Reserved50(); void Reserved51();
        void Reserved52(); void Reserved53(); void Reserved54(); void Reserved55(); void Reserved56(); void Reserved57();
        int AutoFocus();
        void SetAutoFocus(int enabled);
        uint ConnectionTimeout();
        void SetConnectionTimeout(uint milliseconds);
        uint TransactionTimeout();
        void SetTransactionTimeout(uint milliseconds);
    }
    [ComImport, Guid("D22108AA-8AC5-49A5-837B-37BBB3D7591E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Element {
        void Reserved3();
        [return: MarshalAs(UnmanagedType.SafeArray, SafeArraySubType=VarEnum.VT_I4)] int[] RuntimeId();
        void Reserved5();
        Elements All(int scope, [MarshalAs(UnmanagedType.Interface)] Condition condition);
        void Reserved7(); void Reserved8(); void Reserved9(); void Reserved10(); void Reserved11();
        void Reserved12(); void Reserved13();
        [return: MarshalAs(UnmanagedType.IUnknown)] object PatternAs(int id, ref Guid iid);
        void Reserved15();
        [return: MarshalAs(UnmanagedType.IUnknown)] object Pattern(int id);
        void Reserved17(); void Reserved18(); void Reserved19();
        int ProcessId();
        int Role();
        void Reserved22();
        [return: MarshalAs(UnmanagedType.BStr)] string Name();
        void Reserved24(); void Reserved25(); int HasFocus(); void Reserved27();
        int Enabled();
        [return: MarshalAs(UnmanagedType.BStr)] string Id();
        [return: MarshalAs(UnmanagedType.BStr)] string ClassName();
        void Reserved31(); void Reserved32(); void Reserved33(); void Reserved34();
        int Password();
        IntPtr Handle(); void Reserved37(); int Offscreen(); void Reserved39();
        [return: MarshalAs(UnmanagedType.BStr)] string Framework();
    }
    [ComImport, Guid("14314595-B4BC-4055-95F2-58F2E42C9855"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Elements { int Count(); Element At(int index); }
    [ComImport, Guid("352FFBA8-0973-437C-A61F-F64CAFD81DF9"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Condition {}
    [ComImport, Guid("94CF8058-9B8D-4AB9-8BFD-4CD0A33C8C70"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Toggle { void Flip(); int Current(); }
    [ComImport, Guid("A8EFA66A-0FDA-421A-9194-38021F3578EA"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Item { void Select(); void Reserved4(); void Reserved5(); int Selected(); }
    [ComImport, Guid("59213F4F-7346-49E5-B120-80555987A148"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Bar { void Set(double value); double Current(); int ReadOnly(); double Max(); double Min(); }
    [ComImport, Guid("A94CD8B1-0844-4CD6-9D2D-640537AB39E9"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Text { void Set([MarshalAs(UnmanagedType.BStr)] string text); [return: MarshalAs(UnmanagedType.BStr)] string Current(); int ReadOnly(); }

    [ComImport, Guid("32eba289-3583-42c9-9c59-3b6d9a1e9b6a"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Ranges { void Reserved3(); void Reserved4(); RangeList Selection(); void Reserved6(); Range Entire(); }
    [ComImport, Guid("506a921a-fcc9-409f-b23b-37eb74106872"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Caret {
        void Reserved3(); void Reserved4(); void Reserved5(); void Reserved6();
        Range Entire(); void Reserved8(); void Reserved9(); Range Current(out int active);
    }
    [ComImport, Guid("ce4ae76a-e717-4c98-81ea-47371d028eb6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface RangeList { int Count(); Range At(int index); }
    [ComImport, Guid("a543cc6a-f4ae-494b-8239-c814481187a8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Range {
        void Reserved3(); void Reserved4(); int Distance(int endpoint, Range other, int otherEndpoint);
        void Reserved6(); void Reserved7(); void Reserved8(); void Reserved9(); void Reserved10(); void Reserved11();
        [return: MarshalAs(UnmanagedType.BStr)] string Read(int count);
    }
    [ComImport, Guid("88f4d42a-e881-459d-a77c-73bbbb7e02dc"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Scroll {
        void Step(int horizontal, int vertical); void Reserved4();
        double X(); double Y(); double Width(); double Height(); int CanX(); int CanY();
    }
    public sealed class Native {
        Client client;
        Element element;
        int owner;
        public string Stage { get; private set; }
        public bool DefaultAutoFocus { get; private set; }
        public Native() {
            Stage = "client";
            client = (Client)new CUIAutomation8();
            DefaultAutoFocus = client.AutoFocus()!=0;
            client.SetAutoFocus(0);
            client.SetConnectionTimeout(2000);
            client.SetTransactionTimeout(2500);
            if (client.AutoFocus() != 0) throw new InvalidOperationException();
            Stage = "ready";
        }
        public bool AutoFocus { get { return client.AutoFocus()!=0; } }
        T Get<T>(int id) {
            var iid = typeof(T).GUID;
            return (T)element.PatternAs(id, ref iid);
        }
        public int Nodes, Edits, Boxes, Options, Sliders, Foreign;
        public bool DocumentLocal, InputId, PanelId;
        public string InputClass, InputFramework, PanelClass, PanelFramework;
        public int PanelRole, SelectionCount=-2, StartToEnd=-2, CaretToEnd=-2;
        public int InsertionPoint=-2, CaretActive=-1;
        public string EmptyShape;
        const string Original = "Original";
        const string Appended = "Original\u4e2d\u6587\u9a8c\u8bc1\ud83c\udf1f";
        public bool Bind(IntPtr hwnd, int pid, string action) {
            owner = pid;
            Stage = "root";
            var root = client.FromHandle(hwnd);
            if (root.ProcessId() != pid) throw new InvalidOperationException();
            Stage = "tree";
            var nodes = root.All(4, (Condition)client.TrueCondition());
            Nodes = nodes.Count();
            if (Nodes > 256) throw new InvalidOperationException();
            Edits = Boxes = Options = Sliders = Foreign = 0;
            element = null;
            Stage = "match";
            for (int i=0; i<Nodes; ++i) {
                var item = nodes.At(i);
                if (item.ProcessId()!=pid) { Foreign++; continue; }
                if (item.Password()!=0) continue;
                int role=item.Role();
                if (role==50030) {
                    try {
                        Guid iid=typeof(Text).GUID;
                        var doc=(Text)item.PatternAs(10002,ref iid);
                        DocumentLocal=doc.Current().StartsWith("file://");
                    } catch {}
                }
                if (role==50004) {
                    InputId |= item.Id()=="sample-input";
                    InputClass=item.ClassName(); InputFramework=item.Framework();
                    if (item.Id()=="sample-empty") {
                        try {
                            Guid id=typeof(Ranges).GUID;
                            var t=(Ranges)item.PatternAs(10014,ref id);
                            var r=t.Entire();
                            string data=r.Read(64);
                            string shape=(data==null ? "null" : data=="" ? "empty" :
                                 data=="\uFFFC" ? "placeholder" : data==item.Name() ? "name" :
                                 String.IsNullOrWhiteSpace(data) ? "space" : "other");
                            EmptyShape=shape+":"+(data==null ? -1 : data.Length)+":"+
                                       r.Distance(0,r,1)+":"+t.Selection().Count();
                        } catch { EmptyShape="unavailable"; }
                    }
                }
                if (item.Name()=="Scrollable notes") {
                    PanelId=item.Id()=="sample-scroll"; PanelRole=role;
                    PanelClass=item.ClassName(); PanelFramework=item.Framework();
                }
                if (role==50004) Edits++;
                if (role==50002) Boxes++;
                if (role==50007) Options++;
                if (role==50015) Sliders++;
                if (!(action=="value" && role==50004 && item.Name()=="Sample text" ||
                      action=="toggle" && role==50002 && item.Name()=="Show outline" ||
                      action=="select" && role==50007 && item.Name()=="Example 02" ||
                      action=="range" && role==50015 && item.Name()=="Strength" ||
                      action=="scroll" && item.Name()=="Scrollable notes")) continue;
                if (element!=null) throw new InvalidOperationException();
                element=item;
            }
            return element!=null;
        }
        public bool Focused() {
            return element!=null && element.HasFocus()!=0;
        }
        public void ProbeCaret() {
            try {
                var caret=Get<Caret>(10024);
                var pos=caret.Current(out CaretActive);
                InsertionPoint=pos.Distance(1,caret.Entire(),1);
            } catch { InsertionPoint=-3; }
            try {
                var text=Get<Ranges>(10014);
                var selected=text.Selection();
                SelectionCount=selected.Count();
                if (SelectionCount!=1) return;
                var span=selected.At(0);
                StartToEnd=span.Distance(0,span,1);
                CaretToEnd=span.Distance(1,text.Entire(),1);
            } catch { SelectionCount=-1; }
        }
        public int State(string action) {
            Stage="state";
            if (AutoFocus || element==null || element.ProcessId()!=owner ||
                element.Enabled()==0 || element.Password()!=0) throw new InvalidOperationException();
            if (action=="value") {
                var content=Get<Text>(10002).Current();
                return content==Original ? 0 : content==Appended ? 1 : -1;
            }
            if (action=="toggle") return Get<Toggle>(10015).Current();
            if (action=="select") return Get<Item>(10010).Selected()!=0 ? 1 : 0;
            if (action=="range") return (int)Get<Bar>(10003).Current();
            if (action=="scroll") {
                var scroll=Get<Scroll>(10004);
                if (scroll.CanY()==0) throw new InvalidOperationException();
                return scroll.Y()>0 ? 1 : 0;
            }
            throw new InvalidOperationException();
        }
        public void Apply(string action) {
            if (State(action)!=0 || Focused()) throw new InvalidOperationException();
            Stage="apply";
            if (action=="toggle") Get<Toggle>(10015).Flip();
            else if (action=="select") Get<Item>(10010).Select();
            else if (action=="scroll") Get<Scroll>(10004).Step(2,4);
            else if (action=="range") {
                var bar=Get<Bar>(10003);
                if (bar.ReadOnly()!=0 || bar.Min()!=0 || bar.Max()!=10)
                    throw new InvalidOperationException();
                bar.Set(3);
            } else if (action=="value") {
                var value=Get<Text>(10002);
                if (value.ReadOnly()!=0 || value.Current()!=Original)
                    throw new InvalidOperationException();
                value.Set(Appended);
            } else throw new InvalidOperationException();
            Stage="sent";
        }
    }
}
'@
$report = @{ok=$false; attempted=$false; stage='isolation'}
$handle = [IntPtr][long]$env:STOCK_HWND
$owner = [uint32]$env:STOCK_PID
$phase = $env:STOCK_PHASE
$action = $env:STOCK_ACTION
function Mark-Stage([string]$stage) {
    $report.stage = $stage
    [IO.File]::WriteAllText($env:STOCK_RESULT,($report | ConvertTo-Json -Compress -Depth 4))
}
try {
    [PrivateStockGuard]::Start($handle,$owner,$env:STOCK_DESKTOP)
    if (-not [PrivateStockGuard]::Check()) { throw 'INITIAL_FOCUS' }
    if ($action -notin @('value','toggle','select','range','scroll') -or
        $phase -notin @('passive','apply','verify')) { throw 'BAD_REQUEST' }
    Mark-Stage 'client'
    $native = [ElectronStock.Native]::new()
    $report.default_auto_focus = $native.DefaultAutoFocus
    $report.auto_focus = $native.AutoFocus
    Mark-Stage 'bind'
    $found = $false
    for ($i=0; $i -lt 15; $i++) {
        $found = $native.Bind($handle,$owner,$action)
        if ($found) {break}
        Start-Sleep -Milliseconds 100
    }
    if (-not $found) { throw 'NO_MATCH' }
    if ($action -eq 'value') {
        $native.ProbeCaret()
        $report.caret_before = @($native.SelectionCount,$native.StartToEnd,$native.CaretToEnd,$native.CaretActive,$native.InsertionPoint)
    }
    $report.focus_before = $native.Focused()
    $report.before = $native.State($action)
    $report.desired = if ($phase -eq 'passive') {0} elseif ($action -eq 'range') {3} else {1}
    if ($phase -ne 'verify' -and $report.before -ne 0) {throw 'UNEXPECTED_INITIAL_STATE'}
    if (-not [PrivateStockGuard]::Check() -or ($report.focus_before -and $phase -ne 'verify')) {throw 'INITIAL_FOCUS'}
    if ($phase -eq 'apply') {
        Mark-Stage 'submitted'
        $report.attempted = $true
        $native.Apply($action)
    }
    Mark-Stage 'verify'
    for ($i=0; $i -lt 25; $i++) {
        Start-Sleep -Milliseconds 20
        $null = [PrivateStockGuard]::Check()
    }
    $report.after = $native.State($action)
    $report.focus_after = $native.Focused()
    if ($action -eq 'value') {
        $native.ProbeCaret()
        $report.caret_after = @($native.SelectionCount,$native.StartToEnd,$native.CaretToEnd,$native.CaretActive,$native.InsertionPoint)
    }
    if (-not [PrivateStockGuard]::Check() -or $report.focus_after) { throw 'FOCUS_CHANGED' }
    if ($report.after -ne $report.desired) { throw 'READBACK_MISMATCH' }
    if ($phase -eq 'verify' -and $report.before -ne $report.after) { throw 'READBACK_UNSTABLE' }
    $report.stage = 'verified'
    $report.ok = $true
} catch {
    if ($null -ne $native) { $report.native_stage = $native.Stage }
    $report.error = if ($_.Exception.Message -cmatch '^[A-Z_]{3,48}$') { $_.Exception.Message } else { 'PROBE_UNAVAILABLE' }
    $report.hresult = $_.Exception.GetBaseException().HResult
} finally {
    if ($null -ne $native) {
        $report.tree = @{nodes=$native.Nodes;edits=$native.Edits;boxes=$native.Boxes;
                         options=$native.Options;sliders=$native.Sliders;foreign=$native.Foreign}
        $report.context = @{local=$native.DocumentLocal;input_id=$native.InputId;input_class=$native.InputClass;
                            input_framework=$native.InputFramework;panel_id=$native.PanelId;
                            panel_class=$native.PanelClass;panel_role=$native.PanelRole;
                            panel_framework=$native.PanelFramework;empty_shape=$native.EmptyShape}
    }
    $report.initially_active = [PrivateStockGuard]::InitiallyActive
    $report.activation_changed = [PrivateStockGuard]::ActiveChanged
    $report.keyboard_focus_changed = [PrivateStockGuard]::FocusChanged
    $report.focus_events = [PrivateStockGuard]::FocusEvents
    $report.foreground_events = [PrivateStockGuard]::ForegroundEvents
    $report.checks = [PrivateStockGuard]::Checks
    [PrivateStockGuard]::Stop()
}
[IO.File]::WriteAllText($env:STOCK_RESULT,($report | ConvertTo-Json -Compress -Depth 4),
                         [Text.UTF8Encoding]::new($false))
