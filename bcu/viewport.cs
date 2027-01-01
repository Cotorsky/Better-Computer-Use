// The UIAutomationCore COM ABI. Reserved entries preserve the published slot order.
using System;
using System.IO;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text;
using System.Globalization;
using System.Text.RegularExpressions;
using System.Runtime.InteropServices;
namespace BcuViewport {
    [ComImport, Guid("E22AD333-B25F-460C-83D0-0581107395C9")] class CUIAutomation8 {}
    [ComImport, Guid("34723AFF-0C9D-49D0-9896-7AB52DF8CD8A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Client {
        int Same(Element a, Element b); void Reserved4(); void Reserved5();
        Element FromHandle(IntPtr hwnd);
        void Reserved7(); void Reserved8(); void Reserved9(); void Reserved10(); void Reserved11(); void Reserved12(); void Reserved13();
        void Reserved14(); void Reserved15(); Walker RawWalker(); void Reserved17(); void Reserved18(); void Reserved19(); void Reserved20();
        void Reserved21();
        void Reserved22(); Condition Property(int field,[MarshalAs(UnmanagedType.Struct)] object value); void Reserved24(); void Reserved25(); void Reserved26(); void Reserved27();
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
        Element First(int scope, Condition condition);
        Elements All(int scope, [MarshalAs(UnmanagedType.Interface)] Condition condition);
        void Reserved7(); void Reserved8(); void Reserved9(); void Reserved10(); void Reserved11();
        void Reserved12(); void Reserved13();
        [return: MarshalAs(UnmanagedType.IUnknown)] object PatternAs(int id, ref Guid iid);
        void Reserved15();
        void Reserved16();
        void Reserved17(); void Reserved18(); void Reserved19();
        int ProcessId();
        int Role();
        void Reserved22();
        void Reserved23();
        void Reserved24(); void Reserved25(); int Focused(); void Reserved27();
        int Enabled();
        [return: MarshalAs(UnmanagedType.BStr)] string Id();
        [return: MarshalAs(UnmanagedType.BStr)] string ClassName();
        void Reserved31(); void Reserved32(); void Reserved33(); void Reserved34();
        int Password(); IntPtr Handle(); void Reserved37(); int Offscreen(); void Reserved39();
        [return: MarshalAs(UnmanagedType.BStr)] string Framework();
        void Reserved41(); void Reserved42(); void Reserved43(); void Reserved44();
        [return: MarshalAs(UnmanagedType.BStr)] string AriaRole();
    }
    [ComImport, Guid("14314595-B4BC-4055-95F2-58F2E42C9855"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Elements { int Count(); Element At(int index); }
    [ComImport, Guid("352FFBA8-0973-437C-A61F-F64CAFD81DF9"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Condition {}
    [ComImport, Guid("4042c624-389c-4afc-a630-9df854a541fc"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Walker { Element Parent(Element element); }
    [ComImport, Guid("88f4d42a-e881-459d-a77c-73bbbb7e02dc"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface VerticalScroll {
        void Step(int horizontal, int vertical); void Reserved4();
        double X(); double Y(); double Width(); double Height(); int CanX(); int CanY();
    }

    public sealed class Descriptor {
        public string role, framework, selector, anchor, reason;
        public bool unique, eligible;
        public double? percent, view_percent;
        internal Element node;
        internal string pathIdentity, id;
        internal double x, y, width, height;
    }

    public sealed class ClientSession {
        readonly Client client;
        readonly Walker walker;
        int pid, direction;
        IntPtr hwnd;
        Element root;
        Element marker;
        string markerIdentity;
        Descriptor bound;
        public bool AutoFocus { get { return client.AutoFocus()!=0; } }
        public bool Truncated { get; private set; }
        public int Providers { get; private set; }
        public int Skipped { get; private set; }
        public string Stage { get; private set; }
        public string Identity { get; private set; }
        public double Before { get; private set; }
        public double After { get; private set; }
        public string PostIdentity { get; private set; }
        public string FocusScope { get; private set; }
        public bool DocumentMarker { get { return marker!=null; } }

        static void Check(bool ok, string reason) {
            if (!ok) throw new InvalidOperationException(reason);
        }
        static string Digest(params string[] args) {
            using (var hash=SHA256.Create()) {
                byte[] data=hash.ComputeHash(Encoding.UTF8.GetBytes(String.Join("\0",args)));
                return BitConverter.ToString(data).Replace("-","").ToLowerInvariant();
            }
        }
        static string Runtime(Element item) {
            int[] value=item.RuntimeId();
            Check(value!=null && value.Length>=2 && value.Length<=128,"NO_RUNTIME_ID");
            return String.Join(",",value);
        }
        static string Number(double n) { return n.ToString("R",CultureInfo.InvariantCulture); }
        static bool Percent(double n) { return n>=0 && n<=100; }
        static string Role(int role) {
            switch (role) {
                case 50008: return "List";
                case 50026: return "Group";
                case 50030: return "Document";
                case 50033: return "Pane";
                default: return null;
            }
        }
        static VerticalScroll Provider(Element item) {
            var iid=typeof(VerticalScroll).GUID;
            var result=(VerticalScroll)item.PatternAs(10004,ref iid);
            Check(result!=null,"SCROLL_PATTERN_MISSING");
            return result;
        }
        public ClientSession() {
            client=(Client)new CUIAutomation8();
            client.SetAutoFocus(0);
            client.SetConnectionTimeout(1800);
            client.SetTransactionTimeout(2200);
            Check(!AutoFocus,"AUTO_FOCUS_UNSAFE");
            walker=client.RawWalker();
            Stage="ready";
        }
        void Guard(Element element, bool ancestor=false) {
            Check(element!=null && element.ProcessId()==pid,"FOREIGN_OR_UNKNOWN_OWNER");
            Check(element.Password()==0,"SENSITIVE_WINDOW");
            if (element.Focused()!=0)
                Check(ancestor && marker!=null && client.Same(element,marker)!=0,"FOCUSED_ELEMENT");
        }
        void VerifyWindow() {
            Check(!AutoFocus,"AUTO_FOCUS_UNSAFE");
            FocusScope="root";
            Guard(root);
            Check(root.Handle()==hwnd && root.Offscreen()==0 && root.Enabled()!=0,"BAD_WINDOW");
            Check(root.First(4,client.Property(30019,true))==null,"SENSITIVE_WINDOW");
            var current=root.All(4,client.Property(30008,true));
            int count=current.Count();
            marker=null;
            if (count>0) {
                var focused=current.At(0);
                FocusScope=Role(focused.Role()) ?? "other";
                Check(focused.ProcessId()==pid,"FOREIGN_OR_UNKNOWN_OWNER");
                // Chromium reports its root document as focused when no HTML
                // element is focused. Never scroll this marker or allow another
                // focused node. The separate guard requires no Win32 focus.
                Check(count==1 && focused.Role()==50030 && focused.Framework()=="Chrome"
                    && focused.Password()==0 && focused.Focused()!=0
                    && focused.Offscreen()==0 && focused.Enabled()!=0,"FOCUSED_ELEMENT");
                var documents=root.All(4,client.Property(30003,50030));
                Check(documents.Count()==1 && client.Same(focused,documents.At(0))!=0,"FOCUSED_ELEMENT");
                marker=focused;
            }
            string scope=marker==null ? "" : Runtime(marker);
            Check(markerIdentity==null || markerIdentity==scope,"FOCUS_SCOPE_CHANGED");
            markerIdentity=scope;
            FocusScope=null;
        }
        // Avoid titles, names, document addresses and contents. The structure
        // digest contains role, framework, class, AutomationId and ARIA semantics.
        Descriptor Describe(Element target, string framework) {
            if (marker!=null && client.Same(target,marker)!=0) return null;
            Guard(target);
            if (target.Framework()!=framework || Role(target.Role())==null) return null;
            var path=new List<string>();
            var runtime=new List<string>();
            var node=target;
            bool anchored=false;
            bool underMarker=false;
            for (int depth=0; depth<40; depth++) {
                Guard(node,depth>0);
                if (marker!=null && depth>0 && client.Same(node,marker)!=0) underMarker=true;
                bool top=client.Same(node,root)!=0;
                string fw=node.Framework();
                if (!top && fw!=framework && fw!="Win32") return null;
                int role=node.Role();
                if (!top && Role(role)==null && role!=50025 && role!=50032) return null;
                string cls=node.ClassName() ?? "";
                string id=node.Id() ?? "";
                string aria=node.AriaRole() ?? "";
                if (Regex.IsMatch(aria,@"(^|\s)(textbox|searchbox|combobox|spinbutton|password|dialog|alertdialog|menu|slider)(\s|$)",RegexOptions.IgnoreCase))
                    return null;
                if (!top && (!String.IsNullOrWhiteSpace(id) || !String.IsNullOrWhiteSpace(cls)
                        || Regex.IsMatch(aria,"^(region|main|log|feed|article|navigation)$"))) anchored=true;
                path.Add(Digest(fw, role.ToString(), cls, id, aria));
                runtime.Add(Runtime(node));
                if (top) {
                    if (depth==0 || (marker!=null && !underMarker)) return null;
                    string ownId=target.Id() ?? "";
                    return new Descriptor {
                        role=Role(target.Role()), framework=framework, selector=Digest(path.ToArray()),
                        anchor=!String.IsNullOrWhiteSpace(ownId) ? "automation_id" : anchored ? "structure" : "none",
                        node=target, id=ownId, pathIdentity=Digest(markerIdentity,Digest(runtime.ToArray()))};
                }
                node=walker.Parent(node);
            }
            throw new InvalidOperationException("UNBOUND_ANCESTRY");
        }
        void Read(Descriptor item) {
            item.eligible=false;
            if (!item.unique) { item.reason="AMBIGUOUS_VIEWPORT"; return; }
            if (item.anchor=="none") { item.reason="MISSING_ANCHOR"; return; }
            if (item.node.Offscreen()!=0 || item.node.Enabled()==0) { item.reason="UNAVAILABLE"; return; }
            VerticalScroll p=Provider(item.node);
            if (p.CanY()==0) { item.reason="NO_VERTICAL_SCROLL"; return; }
            item.x=p.X(); item.y=p.Y(); item.width=p.Width(); item.height=p.Height();
            if (!(Percent(item.y) && (item.x==-1 || Percent(item.x)) && Percent(item.width)
                    && item.height>0 && item.height<100)) {
                item.reason="UNKNOWN_SCROLL_STATE";
                return;
            }
            item.percent=item.y;
            item.view_percent=item.height;
            item.eligible=true;
        }
        List<Descriptor> Find(string framework, int limit) {
            Stage="checking_window";
            VerifyWindow();
            Check(marker==null || framework=="Chrome","FOCUSED_ELEMENT");
            var nodes=root.All(4,client.Property(30034,true)); // IsScrollPatternAvailable
            int n=nodes.Count();
            Providers=n; Skipped=0;
            Truncated=n>limit;
            Check(n>=0 && n<=1024,"TOO_MANY_VIEWPORTS");
            var found=new List<Descriptor>();
            Stage="checking_structure";
            for(int i=0;i<Math.Min(n,limit);i++) {
                var info=Describe(nodes.At(i),framework);
                if (info!=null) found.Add(info); else Skipped++;
            }
            foreach(var candidate in found) {
                candidate.unique=!Truncated;
                foreach (var other in found)
                    if (candidate!=other && (candidate.selector==other.selector ||
                            (candidate.anchor=="automation_id" && candidate.id==other.id))) {
                        candidate.unique=false; break;
                    }
                Read(candidate);
            }
            return found;
        }
        void Open(IntPtr target,int owner) {
            hwnd=target; pid=owner;
            root=client.FromHandle(hwnd);
        }
        public Descriptor[] Inspect(IntPtr target,int owner,string framework,int limit) {
            Open(target,owner);
            List<Descriptor> result=null;
            // First connection can cause Chromium to construct its UIA tree lazily.
            // Only discovery is retried. No scroll command is repeated.
            for (int i=0;i<8;i++) {
                if (i>0) System.Threading.Thread.Sleep(100);
                result=Find(framework,limit);
                if (Providers>0 || framework!="Chrome") break;
            }
            return result.ToArray();
        }
        static string Stamp(Descriptor d) {
            return Digest(d.pathIdentity,d.selector,Number(d.x),Number(d.y),Number(d.width),Number(d.height));
        }
        Descriptor Resolve(string framework,string role,string selector) {
            Descriptor match=null;
            foreach(var info in Find(framework,256)) {
                if (info.role!=role || info.selector!=selector) continue;
                Check(match==null,"AMBIGUOUS_VIEWPORT");
                match=info;
            }
            Check(!Truncated && match!=null,"VIEWPORT_NOT_FOUND");
            Check(match.eligible,match.reason ?? "VIEWPORT_NOT_ELIGIBLE");
            return match;
        }
        public void Prepare(IntPtr window,int owner,string framework,string role,string selector,int lines,bool verify) {
            Check(lines==1 || lines==-1,"BAD_DIRECTION");
            direction=lines;
            Open(window,owner);
            bound=Resolve(framework,role,selector);
            Before=bound.y;
            if (!verify) Check(direction>0 ? Before<100 : Before>0,"SCROLL_BOUNDARY");
            Identity=Stamp(bound);
            Stage="prepared";
        }
        public bool Unfocused() {
            return !AutoFocus && bound!=null && bound.node.ProcessId()==pid && bound.node.Password()==0
                && bound.node.Focused()==0 && root.Focused()==0;
        }
        public void Commit(string expected) {
            Check(Unfocused() && Identity==expected,"PREVIEW_STALE");
            VerifyWindow();
            var p=Provider(bound.node);
            Check(p.CanY()!=0 && p.X()==bound.x && p.Y()==bound.y &&
                  p.Width()==bound.width && p.Height()==bound.height,"PREVIEW_STALE");
            Check(Unfocused(),"FOCUSED_ELEMENT");
            Stage="scrolling";
            p.Step(2,direction>0 ? 4 : 1); // NoAmount, then SmallIncrement / SmallDecrement.
        }
        public void Verify() {
            var fresh=Resolve(bound.framework,bound.role,bound.selector);
            Check(fresh.pathIdentity==bound.pathIdentity && client.Same(bound.node,fresh.node)!=0,"VIEWPORT_CHANGED");
            Check(fresh.x==bound.x && fresh.width==bound.width && fresh.height==bound.height,
                  "LAYOUT_OR_HORIZONTAL_CHANGE");
            After=fresh.y;
            Check((After-Before)*direction>0,"SCROLL_READBACK_FAILED");
            PostIdentity=Stamp(fresh);
            Stage="verified";
        }
    }
}
