// The UIAutomationCore COM ABI. Reserved entries preserve the published slot order.
using System;
using System.IO;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text;
using System.Globalization;
using System.Text.RegularExpressions;
using System.Runtime.InteropServices;
namespace ElectronNative {
    // IUIAutomationEventHandler. Ignore the sender pointer and event payload.
    [ComVisible(true), Guid("146c3c17-f12e-4e22-8c27-f894b9b79c69"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    public interface ITextNotice { void Notify(IntPtr sender,int eventId); }
    [ComImport, Guid("E22AD333-B25F-460C-83D0-0581107395C9")] class CUIAutomation8 {}
    [ComImport, Guid("34723AFF-0C9D-49D0-9896-7AB52DF8CD8A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Client {
        int Same(Element a, Element b); void Reserved4(); void Reserved5();
        Element FromHandle(IntPtr hwnd);
        void Reserved7(); void Reserved8(); void Reserved9(); void Reserved10(); void Reserved11(); void Reserved12(); void Reserved13();
        Walker ControlWalker(); void Reserved15(); Walker RawWalker(); void Reserved17(); void Reserved18(); void Reserved19(); void Reserved20();
        [return: MarshalAs(UnmanagedType.IUnknown)] object TrueCondition();
        void Reserved22(); Condition Property(int id,[MarshalAs(UnmanagedType.Struct)] object value);
        void Reserved24(); void Reserved25(); void Reserved26(); void Reserved27();
        void Reserved28(); void Reserved29(); void Reserved30(); void Reserved31();
        void Subscribe(int id, Element element, int scope, IntPtr cache, ITextNotice listener);
        void Unsubscribe(int id, Element element, ITextNotice listener);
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
        void Reserved24(); void Reserved25(); int Focused(); int Focusable();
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
    [ComImport, Guid("A94CD8B1-0844-4CD6-9D2D-640537AB39E9"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Value {
        void Set([MarshalAs(UnmanagedType.LPWStr)] string text);
        [return: MarshalAs(UnmanagedType.BStr)] string Current();
        int ReadOnly();
    }
    [ComImport, Guid("828055ad-355b-4435-86d5-3b51c14a9b1b"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Legacy {
        void Reserved3(); void Reserved4(); void Reserved5(); void Reserved6(); void Reserved7();
        [return: MarshalAs(UnmanagedType.BStr)] string Current();
    }
    [ComImport, Guid("32eba289-3583-42c9-9c59-3b6d9a1e9b6a"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Text { void Reserved3(); void Reserved4(); Ranges Selection(); void Reserved6(); Span Entire(); }
    [ComImport, Guid("ce4ae76a-e717-4c98-81ea-47371d028eb6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Ranges { int Count(); Span At(int i); }
    [ComImport, Guid("a543cc6a-f4ae-494b-8239-c814481187a8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Span {
        Span Copy(); void Reserved4(); int Distance(int endpoint, Span other, int target);
        void Reserved6(); void Reserved7(); void Reserved8();
        [return: MarshalAs(UnmanagedType.Struct)] object Attribute(int id);
        void Reserved10(); Element Enclosing();
        [return: MarshalAs(UnmanagedType.BStr)] string GetText(int max);
        void Reserved13(); void Reserved14(); void EndAt(int endpoint, Span other, int otherEndpoint);
    }
    [ComImport, Guid("88f4d42a-e881-459d-a77c-73bbbb7e02dc"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Scroll {
        void Step(int horizontal, int vertical); void Reserved4();
        double X(); double Y(); double Width(); double Height(); int CanX(); int CanY();
    }

    public sealed class Descriptor {
        public string role, selector, id_hash;
        public bool enabled, offscreen;
    }

    public sealed class ClientSession {
        Client client;
        Element root, doc, target;
        string localPath, selector, automationId, action, original, wanted, baseline;
        int owner;
        double x, y;
        public bool AutoFocus { get { return client.AutoFocus()!=0; } }
        public string Stage { get; private set; }
        public bool Truncated { get; private set; }
        public double Before { get; private set; }
        public double After { get; private set; }
        public string Identity { get; private set; }
        public string PostIdentity { get; private set; }

        static void Need(bool condition, string code) {
            if (!condition) throw new InvalidOperationException(code);
        }
        static T Pattern<T>(Element item, int id) {
            var iid=typeof(T).GUID;
            T value=(T)item.PatternAs(id,ref iid);
            Need(value!=null,"PATTERN_UNAVAILABLE");
            return value;
        }
        static string Digest(params string[] values) {
            using (var hash=SHA256.Create()) {
                var bytes=hash.ComputeHash(Encoding.UTF8.GetBytes(String.Join("\0",values)));
                return BitConverter.ToString(bytes).Replace("-","").ToLowerInvariant();
            }
        }
        static string Runtime(Element item) {
            int[] value=item.RuntimeId();
            Need(value!=null && value.Length>=2,"NO_RUNTIME_ID");
            return String.Join(",",value);
        }
        static string Number(double v) {
            return v.ToString("R",CultureInfo.InvariantCulture);
        }
        bool Owned(Element item) {
            return item!=null && item.ProcessId()==owner && item.Password()==0 && item.Framework()=="Chrome";
        }
        static string Role(Element item) {
            if (item.Role()==50004) return "Edit";
            if (item.Role()==50026) return "Group";
            return null;
        }
        public ClientSession() {
            client=(Client)new CUIAutomation8();
            client.SetAutoFocus(0);
            client.SetConnectionTimeout(1500);
            client.SetTransactionTimeout(2000);
            Need(!AutoFocus,"AUTO_FOCUS_UNSAFE");
        }
        string LocalDocument() {
            Stage="LOCAL_DOCUMENT_REQUIRED";
            string uri=Pattern<Value>(doc,10002).Current();
            Uri parsed;
            Need(Uri.TryCreate(uri,UriKind.Absolute,out parsed) && parsed.IsFile &&
                !parsed.IsUnc && parsed.Host=="" && parsed.Query=="" && parsed.Fragment=="",
                "LOCAL_DOCUMENT_REQUIRED");
            string path=Path.GetFullPath(parsed.LocalPath);
            Need(Regex.IsMatch(path,@"^[a-zA-Z]:\\") &&
                 Regex.IsMatch(path,@"\.html?$",RegexOptions.IgnoreCase),"LOCAL_DOCUMENT_REQUIRED");
            return path;
        }
        Elements Nodes(Element ancestor) {
            var nodes=ancestor.All(4,(Condition)client.TrueCondition());
            Need(nodes.Count()<=512,"TREE_TOO_LARGE");
            return nodes;
        }
        Elements Open(IntPtr hwnd,int pid,string expected) {
            Stage="BAD_TARGET";
            owner=pid;
            root=client.FromHandle(hwnd);
            Need(!AutoFocus && root.ProcessId()==owner && root.Handle()==hwnd && root.Password()==0,"BAD_TARGET");
            doc=null;
            // Chromium can initialize its accessibility tree lazily when the
            // first client attaches. Retry only discovery, never an operation.
            for (int attempt=0;attempt<12 && doc==null;attempt++) {
                if (attempt!=0) System.Threading.Thread.Sleep(100);
                var tree=Nodes(root);
                int count=tree.Count();
                for (int i=0;i<count;i++) {
                    var node=tree.At(i);
                    if (node.Role()!=50030) continue;
                    Need(doc==null && Owned(node),"DOCUMENT_AMBIGUOUS");
                    doc=node;
                }
            }
            Need(doc!=null,"DOCUMENT_MISSING");
            localPath=LocalDocument();
            if (expected!=null)
                Need(String.Equals(localPath,expected,StringComparison.OrdinalIgnoreCase),"DOCUMENT_MISMATCH");
            return Nodes(doc);
        }
        string Selector(Element element) {
            var path=new List<string>();
            var walker=client.RawWalker();
            for (int depth=0;depth<25;depth++) {
                Need(Owned(element),"FOREIGN_ANCESTOR");
                path.Add(Digest(element.Framework(),element.Role().ToString(),element.ClassName(),
                                element.Id(),element.AriaRole()));
                if (client.Same(element,doc)!=0) return Digest(path.ToArray());
                element=walker.Parent(element);
            }
            throw new InvalidOperationException("UNBOUND_ANCESTRY");
        }
        public Descriptor[] Inspect(IntPtr hwnd,int pid,int limit) {
            var tree=Open(hwnd,pid,null);
            var output=new List<Descriptor>();
            for (int i=0;i<tree.Count();i++) {
                var node=tree.At(i);
                if (!Owned(node) || Role(node)==null || String.IsNullOrEmpty(node.Id())) continue;
                if (output.Count>=limit) {Truncated=true; break;}
                output.Add(new Descriptor {role=Role(node), selector=Selector(node),
                    id_hash=Digest(node.Id()), enabled=node.Enabled()!=0, offscreen=node.Offscreen()!=0});
            }
            return output.ToArray();
        }
        void Check() {
            Stage="TARGET_CHANGED";
            Need(!AutoFocus && Owned(target) && target.Enabled()!=0 && target.Offscreen()==0 &&
                 target.Focused()==0 && target.Id()==automationId &&
                 Role(target)==(action=="electron.append" ? "Edit" : "Group"),"TARGET_CHANGED");
            Need(localPath==LocalDocument() && Selector(target)==selector,"SELECTOR_CHANGED");
        }
        void EndOfText(string current) {
            Stage="END_POSITION_UNAVAILABLE";
            var text=Pattern<Text>(target,10014);
            var docRange=text.Entire();
            var selected=text.Selection();
            string body=docRange.GetText(2049);
            if (body==null && current.Length==0 && docRange.Distance(0,docRange,1)==0)
                body=String.Empty;
            // Chromium may expose the accessible name as the document text of
            // an empty HTML input. Require both value providers to agree on
            // emptiness, and reject every other non-empty range representation.
            if (current.Length==0 && selected.Count()==0) {
                Need(body==current || (!String.IsNullOrEmpty(body) && body==target.Name()),
                     "TEXT_MODEL_MISMATCH");
                Need(Pattern<Legacy>(target,10018).Current()==String.Empty,"EMPTY_VALUE_UNVERIFIED");
                return;
            }
            Need(body==current,"TEXT_MODEL_MISMATCH");
            Need(selected.Count()==1,"END_POSITION_UNAVAILABLE");
            var span=selected.At(0);
            Need(span.Distance(0,span,1)==0 && span.Distance(1,docRange,1)==0,"CARET_NOT_AT_END");
        }
        string Stamp(string raw) {
            return Digest(Runtime(root),Runtime(doc),Runtime(target),localPath,selector,action,raw);
        }
        public void Prepare(IntPtr hwnd,int pid,string path,string op,string id,string address,
                            string suffix,int steps,bool verifyOnly) {
            Stage="BAD_OPERATION";
            Need(op=="electron.append" || op=="electron.scroll","BAD_OPERATION");
            automationId=id; action=op; selector=address;
            var tree=Open(hwnd,pid,path);
            target=null;
            Stage="CONTROL_NOT_UNIQUE";
            for (int i=0;i<tree.Count();i++) {
                var node=tree.At(i);
                if (node.Id()!=id) continue;
                Need(target==null && Owned(node),"CONTROL_NOT_UNIQUE");
                target=node;
            }
            Need(target!=null,"CONTROL_NOT_FOUND");
            Check();
            if (op=="electron.append") {
                Stage="UNSAFE_TEXT";
                Need(target.AriaRole()=="textbox","NOT_A_TEXTBOX");
                var value=Pattern<Value>(target,10002);
                Need(value.ReadOnly()==0,"READ_ONLY");
                original=value.Current();
                Need(original!=null && original.Length<=2048 &&
                     !Regex.IsMatch(original,@"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]"),"UNSAFE_TEXT");
                if (!verifyOnly) {
                    Need(suffix.Length>=1 && suffix.Length<=256 &&
                         !Regex.IsMatch(suffix,@"[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]"),"UNSAFE_TEXT");
                    EndOfText(original);
                }
                wanted=original+suffix;
                Before=original.Length;
                baseline=Stamp(original);
            } else {
                Stage="SCROLL_UNAVAILABLE";
                var scroll=Pattern<Scroll>(target,10004);
                x=scroll.X(); y=scroll.Y();
                Need(scroll.CanY()!=0 && 0<=y && y<=100,"SCROLL_UNAVAILABLE");
                if (!verifyOnly)
                    Need((steps>0 && y<100 || steps<0 && y>0) && Math.Abs(steps)==1,"SCROLL_BOUNDARY");
                Before=y;
                baseline=Stamp(Number(x)+":"+Number(y));
            }
            Identity=baseline;
        }
        public void Commit(string expected,int steps) {
            Check();
            Need(expected==Identity,"PREVIEW_STALE");
            if (action=="electron.append") {
                var value=Pattern<Value>(target,10002);
                Need(value.ReadOnly()==0 && value.Current()==original && Stamp(original)==expected,"PREVIEW_STALE");
                EndOfText(original);
                value.Set(wanted);
            } else {
                var scroll=Pattern<Scroll>(target,10004);
                Need(scroll.X()==x && scroll.Y()==y && Math.Abs(steps)==1,
                     "PREVIEW_STALE");
                scroll.Step(2,steps>0 ? 4 : 1);
            }
        }
        public bool StillUnfocused() {
            return !AutoFocus && Owned(target) && target.Focused()==0;
        }
        public void Verify(int steps) {
            Check();
            if (action=="electron.append") {
                string actual=Pattern<Value>(target,10002).Current();
                Need(actual==wanted,"TEXT_READBACK_FAILED");
                After=actual.Length;
                PostIdentity=Stamp(actual);
            } else {
                var scroll=Pattern<Scroll>(target,10004);
                After=scroll.Y();
                Need(scroll.X()==x && 0<=After && After<=100 && (After-y)*steps>0,"SCROLL_READBACK_FAILED");
                PostIdentity=Stamp(Number(x)+":"+Number(After));
            }
        }
    }
}
