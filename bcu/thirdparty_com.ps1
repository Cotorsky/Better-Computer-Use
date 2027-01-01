# Windows UIAutomationCore.dll type-library interfaces. Reserved members retain
# COM vtable positions; they are never called. Only fixed pattern calls are exposed.
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text;
using System.Runtime.InteropServices;
namespace BcuQt {
    [ComImport, Guid("E22AD333-B25F-460C-83D0-0581107395C9")] class CUIAutomation8 {}
    [ComImport, Guid("34723AFF-0C9D-49D0-9896-7AB52DF8CD8A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Client {
        int Same(Element a, Element b); void Reserved4(); void Reserved5();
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
        void Reserved24(); void Reserved25(); int Focused(); void Reserved27();
        int Enabled();
        [return: MarshalAs(UnmanagedType.BStr)] string AutomationId();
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
    [ComImport, Guid("32EBA289-3583-42C9-9C59-3B6D9A1E9B6A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface TextSelection {
        void Reserved3(); void Reserved4();
        TextRanges Selection();
        void Reserved6();
        TextRange Document();
    }
    [ComImport, Guid("CE4AE76A-E717-4C98-81EA-47371D028EB6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface TextRanges { int Count(); TextRange At(int index); }
    [ComImport, Guid("A543CC6A-F4AE-494B-8239-C814481187A8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface TextRange { void Reserved3(); void Reserved4(); int CompareEndpoints(int endpoint, TextRange other, int otherEndpoint); }

    [ComImport, Guid("5ED5202E-B2AC-47A6-B638-4B0BF140D78E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface ListSelection { Elements Current(); int Multiple(); }

    public sealed class Descriptor {
        public string role, widget_class, selector;
        public bool enabled, offscreen;
    }

    public sealed class Native {
        Client client;
        Element root, element, choice;
        int owner;
        string original, wanted, operation;
        public string Stage { get; private set; }
        public bool DefaultAutoFocus { get; private set; }
        public bool AutoFocus { get { return client.AutoFocus()!=0; } }
        public int Before { get; private set; }
        public int Desired { get; private set; }
        public bool Truncated { get; private set; }
        public string Identity { get; private set; }
        public Native() {
            Stage = "client";
            client = (Client)new CUIAutomation8();
            DefaultAutoFocus = AutoFocus;
            client.SetAutoFocus(0);
            client.SetConnectionTimeout(2000);
            client.SetTransactionTimeout(2500);
            Require(!AutoFocus);
            Stage = "ready";
        }
        static void Require(bool valid) {
            if (!valid) throw new InvalidOperationException();
        }
        static T Get<T>(Element target, int id) {
            var iid = typeof(T).GUID;
            return (T)target.PatternAs(id, ref iid);
        }
        void CheckCaret() {
            Stage = "caret";
            var text = Get<TextSelection>(element,10014);
            var selection = text.Selection();
            Require(selection != null && selection.Count()==1);
            var range=selection.At(0);
            // A collapsed range at the end of the document is mandatory.
            Require(range.CompareEndpoints(0,range,1)==0 && range.CompareEndpoints(1,text.Document(),1)==0);
            Stage = "state";
        }
        static string Digest(params string[] fields) {
            using (var sha = SHA256.Create()) {
                var hash = sha.ComputeHash(Encoding.UTF8.GetBytes(String.Join("\0", fields)));
                return BitConverter.ToString(hash).Replace("-","").ToLowerInvariant();
            }
        }
        static string Runtime(Element item) {
            int[] id = item.RuntimeId();
            Require(id!=null && id.Length>=2);
            return String.Join(",", id);
        }
        static string Role(Element item) {
            switch(item.Role()) {
                case 50002: return item.ClassName()=="QCheckBox" ? "CheckBox" : null;
                case 50004: return item.ClassName()=="QLineEdit" ? "Edit" : null;
                case 50008: return item.ClassName()=="QListWidget" ? "List" : null;
                case 50014: return item.ClassName()=="QScrollBar" ? "ScrollBar" : null;
                default: return null;
            }
        }
        bool Safe(Element item) {
            return item!=null && item.ProcessId()==owner && item.Password()==0 && item.Framework()=="Qt";
        }
        bool Available(Element item) {
            return Safe(item) && item.Enabled()!=0 && item.Offscreen()==0;
        }
        Elements Descendants(IntPtr hwnd, int pid) {
            Stage = "root";
            owner = pid;
            root = client.FromHandle(hwnd);
            Require(!AutoFocus && Safe(root) && root.Handle()==hwnd);
            Stage = "tree";
            return root.All(4,(Condition)client.TrueCondition());
        }
        string Selector(Element item) {
            string id = item.AutomationId();
            Require(!String.IsNullOrWhiteSpace(id));
            return Digest("Qt", Role(item), item.ClassName(), id);
        }
        public Descriptor[] Inspect(IntPtr hwnd, int pid, int limit) {
            var nodes = Descendants(hwnd,pid);
            int n = nodes.Count();
            Truncated = n>limit;
            var results = new List<Descriptor>();
            for (int i=0; i<Math.Min(n,limit); i++) {
                var item = nodes.At(i);
                if (!Safe(item) || Role(item)==null || String.IsNullOrWhiteSpace(item.AutomationId())) continue;
                results.Add(new Descriptor {role=Role(item), widget_class=item.ClassName(), selector=Selector(item),
                                           enabled=item.Enabled()!=0, offscreen=item.Offscreen()!=0});
            }
            return results.ToArray();
        }
        public void Prepare(IntPtr hwnd, int pid, string action, string selector, string label, int number, string suffix) {
            element = null; choice = null; operation = action; original = ""; wanted = "";
            var nodes = Descendants(hwnd,pid);
            int n = nodes.Count();
            Require(n<=160 && Available(root));
            Stage = "match";
            for (int i=0;i<n;i++) {
                var item = nodes.At(i);
                if (!Safe(item) || Role(item)==null || String.IsNullOrWhiteSpace(item.AutomationId())) continue;
                if (Selector(item)!=selector) continue;
                Require(element==null);
                element = item;
            }
            Require(Available(element));
            Stage = "state";
            string extra = "";
            if (action=="qt.check" && Role(element)=="CheckBox") {
                Require(label.Length>0 && element.Name()==label && (number==0 || number==1));
                Before = Get<Toggle>(element,10015).Current();
                Require(Before==0 || Before==1);
                Desired = number;
                extra = label;
            } else if (action=="qt.select" && Role(element)=="List") {
                var selection = Get<ListSelection>(element,10001);
                Require(selection.Multiple()==0 && label.Length>0);
                var selected = selection.Current();
                Require(selected.Count()==1);
                var current = selected.At(0);
                var children = element.All(2,(Condition)client.TrueCondition());
                int count = children.Count();
                Require(count<=160 && number>=0 && number<count);
                Before = -1;
                for (int i=0; i<count; i++) {
                    var candidate = children.At(i);
                    Require(Safe(candidate) && candidate.Role()==50007);
                    if (client.Same(current,candidate)!=0) Before = i;
                    if (candidate.Name()==label) {
                        Require(choice==null && i==number);
                        choice=candidate;
                    }
                }
                Require(Before>=0 && Available(choice));
                Desired = number;
                extra = Digest(Runtime(choice), Runtime(current), label, count.ToString());
            } else if (action=="qt.scroll" && Role(element)=="ScrollBar") {
                var bar = Get<Bar>(element,10003);
                Require(bar.ReadOnly()==0 && number!=0 && Math.Abs(number)<=10);
                double low=bar.Min(), high=bar.Max(), value=bar.Current();
                Require(low>=0 && high<=Int32.MaxValue && value==Math.Truncate(value) && value>=low && value<=high);
                Before=(int)value;
                Desired=checked(Before+number);
                Require(Desired>=low && Desired<=high);
                extra=low.ToString()+"-"+high.ToString();
            } else if (action=="qt.append" && Role(element)=="Edit") {
                var text = Get<Text>(element,10002);
                Require(text.ReadOnly()==0 && element.Focused()==0 && suffix.Length>0 && suffix.Length<=512);
                CheckCaret();
                original = text.Current();
                Require(original!=null && original.Length<=4096 && original.IndexOf('\0')<0);
                wanted = original + suffix;
                Before=original.Length;
                Desired=wanted.Length;
                extra=Digest(original,wanted);
            } else { throw new InvalidOperationException(); }
            Identity=Digest(Runtime(root),Runtime(element),selector,action,Before.ToString(),Desired.ToString(),extra);
            Stage="bound";
        }
        public void Commit(string expected) {
            Require(!AutoFocus && Identity!=null && Identity==expected && Available(element));
            if (Desired==Before) return;
            Stage = "commit";
            if (operation=="qt.check") {
                var provider=Get<Toggle>(element,10015);
                Require(provider.Current()==Before);
                provider.Flip();
            } else if (operation=="qt.select") {
                Require(Available(choice));
                var provider=Get<Item>(choice,10010);
                Require(provider.Selected()==0);
                provider.Select();
            } else if (operation=="qt.scroll") {
                var provider=Get<Bar>(element,10003);
                Require(provider.Current()==Before && provider.ReadOnly()==0);
                provider.Set(Desired);
            } else if (operation=="qt.append") {
                var provider=Get<Text>(element,10002);
                CheckCaret();
                Require(element.Focused()==0 && provider.ReadOnly()==0 && provider.Current()==original);
                provider.Set(wanted);
            } else { throw new InvalidOperationException(); }
            Stage = "sent";
        }
        public bool Verified() {
            if (AutoFocus || !Available(element)) return false;
            if (operation=="qt.check") return Get<Toggle>(element,10015).Current()==Desired;
            if (operation=="qt.select") {
                var selected=Get<ListSelection>(element,10001).Current();
                return selected.Count()==1 && client.Same(selected.At(0),choice)!=0 && Get<Item>(choice,10010).Selected()!=0;
            }
            if (operation=="qt.scroll") return Get<Bar>(element,10003).Current()==Desired;
            if (operation=="qt.append") return Get<Text>(element,10002).Current()==wanted;
            return false;
        }
    }
}
'@
