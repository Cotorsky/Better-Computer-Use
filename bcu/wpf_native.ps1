# The loader supplies the common UIAutomationCore.dll COM declarations below.
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text;
using System.Runtime.InteropServices;
namespace BcuWpf {
    // SHARED_UIA_INTERFACES
    [ComImport, Guid("88F4D42A-E881-459D-A77C-73BBBB7E02DC"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Scroll {
        void Step(int horizontal,int vertical); void Reserved4(); void Reserved5();
        double Percent(); void Reserved7(); double ViewSize(); void Reserved9(); int Vertical();
    }
    [ComImport, Guid("C690FDB2-27A8-423C-812D-429773C9084E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface ItemContainer {
        Element Next(Element previous, int property, [MarshalAs(UnmanagedType.Struct)] object ignored);
    }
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
                case 50002: return item.ClassName()=="CheckBox" ? "CheckBox" : null;
                case 50004: return item.ClassName()=="TextBox" ? "Edit" : null;
                case 50008: return item.ClassName()=="ListBox" ? "List" : null;

                default: return null;
            }
        }
        bool Safe(Element item) {
            return item!=null && item.ProcessId()==owner && item.Password()==0 && item.Framework()=="WPF";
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
            return Digest("WPF", Role(item), item.ClassName(), id);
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
        List<Element> Rows() {
            var all = element.All(4,(Condition)client.TrueCondition());
            var rows = new List<Element>();
            int n=all.Count();
            Require(n>0 && n<=160);
            for (int i=0;i<n;i++) {
                var child=all.At(i);
                Require(Safe(child) && child.Role()!=50008);
                if (child.Role()==50007) {
                    Require(child.ClassName()=="ListBoxItem");
                    rows.Add(child);
                }
            }
            return rows;
        }
        int Top(out int max) {
            var viewer=Get<Scroll>(element,10004);
            Require(viewer.Vertical()!=0);
            // Normal WPF virtualization exposes only a few realized rows in the UIA tree.
            // Ask the item container for each entry, without realizing or reading it.
            var container=Get<ItemContainer>(element,10019);
            Element last=null;
            int count=0;
            while ((last=container.Next(last,0,null))!=null) {
                count++;
                Require(count<=160);
            }
            Require(count>0);
            double size=viewer.ViewSize()*count/100;
            Require(size>0 && size<count && Math.Abs(size-Math.Round(size))<0.00001);
            max=count-(int)Math.Round(size);
            double index=viewer.Percent()*max/100;
            Require(index>=0 && index<=max && Math.Abs(index-Math.Round(index))<0.00001);
            return (int)Math.Round(index);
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
            if (action=="wpf.check" && Role(element)=="CheckBox") {
                Require(label.Length>0 && element.Name()==label && (number==0 || number==1));
                Before = Get<Toggle>(element,10015).Current();
                Require(Before==0 || Before==1);
                Desired = number;
                extra = label;
            } else if (action=="wpf.select" && Role(element)=="List") {
                var selection = Get<ListSelection>(element,10001);
                Require(selection.Multiple()==0 && label.Length>0);
                var selected = selection.Current();
                Require(selected.Count()==1);
                var current = selected.At(0);
                var children = Rows();
                int count = children.Count;
                Require(count<=160 && number>=0 && number<count);
                Before = -1;
                for (int i=0; i<count; i++) {
                    var candidate = children[i];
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
            } else if (action=="wpf.scroll" && Role(element)=="List") {
                Require(number==-1 || number==1);
                int max;
                Before = Top(out max);
                Desired = Before + number;
                Require(Desired>=0 && Desired<=max);
                extra=max.ToString();
            } else if (action=="wpf.append" && Role(element)=="Edit") {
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
            if (operation=="wpf.check") {
                var provider=Get<Toggle>(element,10015);
                Require(provider.Current()==Before);
                provider.Flip();
            } else if (operation=="wpf.select") {
                Require(Available(choice));
                var provider=Get<Item>(choice,10010);
                Require(provider.Selected()==0);
                provider.Select();
            } else if (operation=="wpf.scroll") {
                int max;
                Require(Top(out max)==Before);
                Get<Scroll>(element,10004).Step(2,Desired>Before ? 4 : 1);
            } else if (operation=="wpf.append") {
                var provider=Get<Text>(element,10002);
                CheckCaret();
                Require(element.Focused()==0 && provider.ReadOnly()==0 && provider.Current()==original);
                provider.Set(wanted);
            } else { throw new InvalidOperationException(); }
            Stage = "sent";
        }
        public bool Verified() {
            if (AutoFocus || !Available(element)) return false;
            if (operation=="wpf.check") return Get<Toggle>(element,10015).Current()==Desired;
            if (operation=="wpf.select") {
                var selected=Get<ListSelection>(element,10001).Current();
                return selected.Count()==1 && client.Same(selected.At(0),choice)!=0 && Get<Item>(choice,10010).Selected()!=0;
            }
            if (operation=="wpf.scroll") { int max; return Top(out max)==Desired; }
            if (operation=="wpf.append") return Get<Text>(element,10002).Current()==wanted;
            return false;
        }
    }
}
'@
