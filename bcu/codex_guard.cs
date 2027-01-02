// Native focus monitor for a single verified desktop window, in either lane.
using System;
using System.Text;
using System.Runtime.InteropServices;

public static class DraftGuard {
    [StructLayout(LayoutKind.Sequential)]
    struct Gui {
        public int size, flags;
        public IntPtr active, focus, capture, menu, move, caret;
        public int l,t,r,b;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct Msg {
        public IntPtr window;
        public uint message;
        public UIntPtr w;
        public IntPtr l;
        public uint time;
        public int x,y;
        public uint extra;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct LastInput {public uint size, time;}
    delegate void Observer(IntPtr hook,uint evt,IntPtr h,int obj,int child,uint thread,uint stamp);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(uint thread);
    [DllImport("user32.dll")] static extern IntPtr OpenInputDesktop(uint flags,bool inherit,uint access);
    [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr desk);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetUserObjectInformation(
        IntPtr h,int index,StringBuilder result,int bytes,out int need);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out uint pid);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint thread, ref Gui info);
    [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LastInput info);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool PeekMessage(out Msg msg,IntPtr h,uint first,uint last,uint remove);
    [DllImport("user32.dll")] static extern IntPtr SetWinEventHook(uint first,uint last,IntPtr module,
        Observer callback,uint pid,uint thread,uint flags);
    [DllImport("user32.dll")] static extern bool UnhookWinEvent(IntPtr hook);

    static IntPtr target, initial, hookFg, hookFocus;
    static uint pid,tid,last;
    static Gui start;
    static string desktop;
    static readonly Observer callback=Observe;
    public static int FocusEvents,ForegroundEvents,Checks;
    public static bool Foreground,Changed;
    public static string Error;
    static void Observe(IntPtr hook,uint evt,IntPtr hwnd,int obj,int child,uint thread,uint stamp){
        if(evt==3) ForegroundEvents++;
        if(evt==0x8005) FocusEvents++;
    }
    static void Require(bool condition, string code){
        if(!condition){Error=code;throw new InvalidOperationException(code);}
    }
    static uint Last(){
        var info=new LastInput{size=(uint)Marshal.SizeOf(typeof(LastInput))};
        Require(GetLastInputInfo(ref info),"INPUT_UNVERIFIED");
        return info.time;
    }
    static string Desktop(IntPtr h){
        int need;
        var buf=new StringBuilder(256);
        Require(h!=IntPtr.Zero && GetUserObjectInformation(h,2,buf,512,out need),"DESKTOP_UNVERIFIED");
        return buf.ToString();
    }
    static Gui State(){
        var s=new Gui{size=Marshal.SizeOf(typeof(Gui))};
        Require(GetGUIThreadInfo(tid,ref s),"THREAD_UNVERIFIED");
        return s;
    }
    static void VerifyDesktop(){
        uint now;
        IntPtr input=OpenInputDesktop(0,false,1);
        try {
            Require(Desktop(input)==desktop && Desktop(GetThreadDesktop(tid))==desktop &&
                    desktop==Desktop(GetThreadDesktop(GetCurrentThreadId())),"DESKTOP_CHANGED");
            Require(GetWindowThreadProcessId(target,out now)==tid && now==pid &&
                    IsWindowVisible(target)&&IsWindowEnabled(target)&&!IsIconic(target),"TARGET_CHANGED");
        } finally {if(input!=IntPtr.Zero) CloseDesktop(input);}
    }
    public static void Start(IntPtr hwnd,uint owner,IntPtr expected,string lane){
        target=hwnd; pid=owner;
        uint actual,fgPid;
        tid=GetWindowThreadProcessId(target,out actual);
        initial=GetForegroundWindow();
        Require(tid!=0 && actual==owner && initial!=IntPtr.Zero && initial==expected,"TARGET_CHANGED");
        Require(GetWindowThreadProcessId(initial,out fgPid)!=0,"FOREGROUND_UNKNOWN");
        Foreground=initial==target;
        Require(Foreground || fgPid!=pid,"OTHER_HOST_WINDOW_ACTIVE");
        Require(lane==(Foreground?"foreground":"background"),"LANE_CHANGED");
        desktop=Desktop(GetThreadDesktop(GetCurrentThreadId()));
        VerifyDesktop();
        hookFg=SetWinEventHook(3,3,IntPtr.Zero,callback,0,0,0);
        hookFocus=SetWinEventHook(0x8005,0x8005,IntPtr.Zero,callback,pid,0,0);
        Require(hookFg!=IntPtr.Zero&&hookFocus!=IntPtr.Zero,"MONITOR_UNAVAILABLE");
        start=State();
        Require(Foreground ? start.active==target : (start.active==IntPtr.Zero && start.focus==IntPtr.Zero),
                "HOST_ACTIVATION_AMBIGUOUS");
        if(Foreground) last=Last();
        Check();
    }
    public static void Check(){
        VerifyDesktop();
        Msg msg;
        PeekMessage(out msg,IntPtr.Zero,0x8000,0xffff,0);
        Gui current=State();
        Checks++;
        Changed |= initial!=GetForegroundWindow() || start.active!=current.active ||
                   start.focus!=current.focus || FocusEvents!=0 || ForegroundEvents!=0;
        Require(!Changed,"FOCUS_CHANGED");
        Require(current.capture==IntPtr.Zero && current.menu==IntPtr.Zero && current.move==IntPtr.Zero &&
                (current.flags & 30)==0,"HOST_INTERACTION");
    }
    public static void BeforeWrite(bool focused){
        Check();
        if(Foreground) {
            uint now=Last();
            Require(now==last && unchecked((uint)Environment.TickCount-now)>=(focused?900U:650U),"USER_INPUT_ACTIVE");
        }
    }
    public static void Close(){
        if(hookFocus!=IntPtr.Zero) UnhookWinEvent(hookFocus);
        if(hookFg!=IntPtr.Zero) UnhookWinEvent(hookFg);
    }
}
