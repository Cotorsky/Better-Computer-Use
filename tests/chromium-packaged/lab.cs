namespace ElectronNative {
    using System;
    using System.Runtime.InteropServices;
    [ComImport, Guid("619be086-1f4e-4ee4-bafa-210128738730"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface LabExpand { void Expand(); void Collapse(); int State(); }
    [ComImport, Guid("fb377fbe-8ea6-46d5-9c73-6499642d3059"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface LabInvoke { void Invoke(); }
    [ComImport, Guid("A8EFA66A-0FDA-421A-9194-38021F3578EA"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface LabSelect { void Select(); void Add(); void Reserved5(); int Selected(); }
    [ComImport, Guid("D22108AA-8AC5-49A5-837B-37BBB3D7591E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface LabNode {
        void R3(); void R4(); void R5(); void R6(); void R7(); void R8(); void R9(); void R10();
        void R11(); void R12(); void R13(); void R14(); void R15(); void R16(); void R17(); void R18();
        void R19(); void R20(); void R21(); void R22(); void R23(); void R24(); void R25(); void R26();
        int Focusable();
    }
    public sealed class Lab {
        Client client;
        Element target, document;
        int owner;
        public bool HasExpand, HasInvoke, HasSelection, HasValue, HasScroll;
        public int Role, Nodes, NamedIds;
        public bool LocalArchive, FocusBefore, FocusAfter, LogicalChange, Focusable;
        public int ParentExpanded=-1;
        public string Stage;
        string initial;
        public Lab() {
            client=(Client)new CUIAutomation8();
            client.SetAutoFocus(0);
            client.SetConnectionTimeout(1500);
            client.SetTransactionTimeout(2000);
            if(client.AutoFocus()!=0) throw new InvalidOperationException();
        }
        T Get<T>(Element e, int kind) {
            Guid guid=typeof(T).GUID;
            return (T)e.PatternAs(kind, ref guid);
        }
        bool Has<T>(int kind) {
            try { return Get<T>(target,kind)!=null; } catch { return false; }
        }
        Elements Tree(Element root) { return root.All(4,(Condition)client.TrueCondition()); }
        string Focus() {
            var nodes=Tree(document);
            string value=document.Focused()!=0 ? "document" : "";
            for (int i=0; i<nodes.Count(); ++i) {
                var item=nodes.At(i);
                if(item.ProcessId()==owner && item.Focused()!=0)
                    value+=":"+String.Join(",",item.RuntimeId());
            }
            return value;
        }
        public void Bind(IntPtr hwnd,int pid,string id) {
            Stage="root"; owner=pid;
            var root=client.FromHandle(hwnd);
            if (root.Handle()!=hwnd || root.ProcessId()!=pid) throw new InvalidOperationException();
            Stage="tree";
            for(int a=0; a<12 && document==null; a++) {
                if (a!=0) System.Threading.Thread.Sleep(100);
                var nodes=Tree(root);
                Nodes=nodes.Count();
                for (int i=0; i<Nodes; ++i) {
                    var item=nodes.At(i);
                    if(item.ProcessId()!=pid || item.Role()!=50030) continue;
                    if(document!=null) throw new InvalidOperationException();
                    document=item;
                }
            }
            Stage="document";
            var link=new Uri(Get<Value>(document,10002).Current());
            LocalArchive=link.IsFile && !link.IsUnc &&
                         link.AbsolutePath.EndsWith("/resources/app.asar/index.html");
            if(!LocalArchive) throw new InvalidOperationException();
            Stage="control";
            var items=Tree(document);
            for(int i=0; i<items.Count(); ++i) {
                var item=items.At(i);
                if(item.ProcessId()!=pid || item.Password()!=0) continue;
                if(!String.IsNullOrEmpty(item.Id())) NamedIds++;
                if(item.Id()!=id) continue;
                if(target!=null || item.Offscreen()!=0 || item.Enabled()==0) throw new InvalidOperationException();
                target=item;
            }
            if(target==null) throw new InvalidOperationException();
            Stage="inspect";
            Role=target.Role();
            Focusable=((LabNode)target).Focusable()!=0;
            HasExpand=Has<LabExpand>(10005);
            HasInvoke=Has<LabInvoke>(10000);
            HasSelection=Has<LabSelect>(10010);
            HasValue=Has<Value>(10002);
            HasScroll=Has<Scroll>(10004);
            FocusBefore=target.Focused()!=0;
            initial=Focus();
        }
        public int State() {
            if(target.Id()=="help-label" || target.Id()=="summary-target") {
                string wanted=target.Id()=="help-label" ? "help-panel" : "nested-panel";
                var entries=Tree(document);
                int visible=0;
                for(int i=0;i<entries.Count();i++) {
                    var e=entries.At(i);
                    if(e.ProcessId()==owner && e.Id()==wanted && e.Offscreen()==0)
                        visible=1;
                    if(e.ProcessId()==owner && e.Id()=="summary-parent")
                        ParentExpanded=Get<LabExpand>(e,10005).State();
                }
                return visible;
            }
            if(HasExpand) return Get<LabExpand>(target,10005).State();
            if(HasSelection) return Get<LabSelect>(target,10010).Selected();
            return -1;
        }
        public void Act(string action) {
            if(client.AutoFocus()!=0 || target.ProcessId()!=owner || target.Focused()!=0 || target.Password()!=0)
                throw new InvalidOperationException();
            Stage="request";
            if(action=="expand" && target.Id()=="summary-static" && HasExpand && State()==0)
                Get<LabExpand>(target,10005).Expand();
            else if(action=="popup" && target.Id()=="notes-popup" && HasExpand && State()==0)
                Get<LabExpand>(target,10005).Expand();
            else if(action=="invoke-summary" && target.Id()=="summary-static" && HasInvoke)
                Get<LabInvoke>(target,10000).Invoke();
            else if(action=="invoke-popup" && target.Id()=="notes-popup" && HasInvoke)
                Get<LabInvoke>(target,10000).Invoke();
            else if(action=="label" && target.Id()=="help-label" && HasInvoke && State()==0)
                Get<LabInvoke>(target,10000).Invoke();
            else if(action=="nested" && target.Id()=="summary-target" && HasInvoke && State()==0)
                Get<LabInvoke>(target,10000).Invoke();
            else if(action=="select" && target.Id()=="part-one" && HasSelection && State()==0)
                Get<LabSelect>(target,10010).Select();
            else if(action=="add" && target.Id()=="part-one" && HasSelection && State()==0)
                Get<LabSelect>(target,10010).Add();
            else throw new InvalidOperationException();
            Stage="acted";
        }
        public void Check() {
            FocusAfter=target.Focused()!=0;
            LogicalChange|=FocusBefore!=FocusAfter;
        }
        public void Finish() { LogicalChange|=initial!=Focus(); }
    }
}
