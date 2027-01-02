// Compiled in the same assembly as electron_native.cs for its UIAutomation ABI.
// No control receiver or user-supplied executable code is loaded into the target.
namespace ElectronNative {
    using System;
    using System.IO;
    using System.Text;
    using System.Collections.Generic;
    using System.Globalization;
    using System.Runtime.InteropServices;
    using System.Security.Cryptography;

    [ComImport, Guid("D22108AA-8AC5-49A5-837B-37BBB3D7591E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface KeyboardNode {
        void R3(); void R4(); void R5(); void R6(); void R7(); void R8(); void R9(); void R10();
        void R11(); void R12(); void R13(); void R14(); void R15(); void R16(); void R17(); void R18();
        void R19(); void R20(); void R21(); void R22(); void R23(); void R24(); void R25(); void R26();
        int Focusable();
    }
    [ComImport, Guid("619be086-1f4e-4ee4-bafa-210128738730"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Expansion { void Reserved3(); void Reserved4(); int State(); }
    [ComImport, Guid("fb377fbe-8ea6-46d5-9c73-6499642d3059"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Disclosure { void Invoke(); }
    [ComImport, Guid("A8EFA66A-0FDA-421A-9194-38021F3578EA"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface SelectionInfo { void Select(); void Reserved4(); void Reserved5(); int Selected(); }
    [ComImport, Guid("5ED5202E-B2AC-47A6-B638-4B0BF140D78E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface SingleList { Elements Selection(); int Multiple(); }

    public sealed class Candidate {
        public string role, selector, id_hash;
        public bool enabled, offscreen, focusable, scroll, value, expand, selection, invoke;
    }

    public sealed class PackagedSession {
        Client client;
        ClientSession text;
        int pid;
        Element root, document, target;
        string path, action, selector, address, role, parentId, panelId, caption;
        string focus, runtime;
        string options;
        double x, y;
        int desired;
        public bool AutoFocus { get { return client.AutoFocus()!=0 || (text!=null && text.AutoFocus); } }
        public bool Truncated { get; private set; }
        public string Identity { get; private set; }
        public string PostIdentity { get; private set; }
        public double Before { get; private set; }
        public double After { get; private set; }
        public int Documents { get; private set; }
        public PackagedSession() {
            client=(Client)new CUIAutomation8();
            client.SetAutoFocus(0);
            client.SetConnectionTimeout(3000);
            client.SetTransactionTimeout(2000);
            Require(!AutoFocus,"AUTO_FOCUS_UNSAFE");
        }
        static void Require(bool valid,string error) {
            if(!valid) throw new InvalidOperationException(error);
        }
        static T Get<T>(Element element,int type) {
            Guid id=typeof(T).GUID;
            var result=(T)element.PatternAs(type,ref id);
            Require(result!=null,"PATTERN_UNAVAILABLE");
            return result;
        }
        static bool Supports<T>(Element element,int type) {
            try { return Get<T>(element,type)!=null; } catch { return false; }
        }
        static string Hash(params string[] parts) {
            using (var sha=SHA256.Create()) {
                byte[] data=Encoding.UTF8.GetBytes(String.Join("\0",parts));
                return BitConverter.ToString(sha.ComputeHash(data)).Replace("-","").ToLowerInvariant();
            }
        }
        static string Runtime(Element element) {
            var id=element.RuntimeId();
            Require(id!=null && id.Length>=2,"NO_RUNTIME_ID");
            return String.Join(",",id);
        }
        static string Role(Element item) {
            switch(item.Role()) {
                case 50000: return "Button";
                case 50004: return "Edit";
                case 50007: return "ListItem";
                case 50008: return "List";
                case 50026: return "Group";
                case 50030: return "Document";
                case 50033: return "Pane";
                default: return null;
            }
        }
        bool Owned(Element item) {
            return item!=null && item.ProcessId()==pid && item.Password()==0 && item.Framework()=="Chrome";
        }
        Elements Descendants(Element element) {
            return element.All(4,(Condition)client.TrueCondition());
        }
        Elements Open(IntPtr hwnd,int owner) {
            pid=owner;
            try {
                root=client.FromHandle(hwnd);
                Require(!AutoFocus && root!=null && root.ProcessId()==pid && root.Handle()==hwnd && root.Password()==0,"BAD_TARGET");
            } catch(COMException){throw new InvalidOperationException("CHROMIUM_CONNECTION_UNAVAILABLE");}
            Elements tree=null;
            document=null; Documents=0;
            for(int retry=0;retry<10 && Documents==0;retry++) {
                if(retry>0) System.Threading.Thread.Sleep(100);
                tree=Descendants(root);
                int count=tree.Count();
                Require(count<=4096,"TREE_TOO_LARGE");
                for(int n=0;n<count;n++) {
                    var item=tree.At(n);
                    if(item.Role()==50030) { Documents++; document=item; }
                }
            }
            if(Documents!=1 || !Owned(document)) document=null;
            return tree;
        }
        string PathTo(Element item) {
            var walker=client.RawWalker();
            var components=new List<string>();
            for(int depth=0;depth<25 && Owned(item);depth++) {
                components.Add(Hash(item.Framework(),item.Role().ToString(),item.ClassName(),item.Id(),item.AriaRole()));
                if(client.Same(item,document)!=0) return Hash(components.ToArray());
                item=walker.Parent(item);
            }
            return "";
        }
        public Candidate[] Inspect(IntPtr hwnd,int owner,int limit) {
            var tree=Open(hwnd,owner);
            int count=tree.Count();
            var list=new List<Candidate>();
            for(int n=0;n<count;n++) {
                var item=tree.At(n);
                string kind=Role(item);
                if(kind==null || !Owned(item)) continue;
                if(list.Count>=limit) {Truncated=true; break;}
                string id=item.Id();
                list.Add(new Candidate {
                    role=kind, selector=document==null ? "" : PathTo(item),
                    id_hash=String.IsNullOrEmpty(id) ? "" : Hash(id),
                    enabled=item.Enabled()!=0, offscreen=item.Offscreen()!=0,
                    focusable=((KeyboardNode)item).Focusable()!=0,
                    scroll=Supports<Scroll>(item,10004), value=Supports<Value>(item,10002),
                    selection=Supports<SelectionInfo>(item,10010), invoke=Supports<Disclosure>(item,10000),
                    expand=Supports<Expansion>(item,10005)
                });
            }
            return list.ToArray();
        }
        void LocalDocument() {
            Uri uri;
            Require(Uri.TryCreate(Get<Value>(document,10002).Current(),UriKind.Absolute,out uri) &&
                uri.IsFile && !uri.IsUnc && uri.Host=="" && uri.Query=="" && uri.Fragment=="" &&
                String.Equals(Path.GetFullPath(uri.LocalPath),path,StringComparison.OrdinalIgnoreCase),
                "DOCUMENT_MISMATCH");
        }
        string FocusState(Elements nodes) {
            var result=new List<string>();
            if(document.Focused()!=0) result.Add(Runtime(document));
            int count=nodes.Count();
            for(int n=0;n<count;n++) {
                var item=nodes.At(n);
                if(item.ProcessId()==pid && item.Focused()!=0) result.Add(Runtime(item));
            }
            return Hash(result.ToArray());
        }
        void ValidateTarget() {
            Require(!AutoFocus && Owned(target) && target.Enabled()!=0 && target.Offscreen()==0 &&
                target.Focused()==0 && (target.Id()??"")==address && Role(target)==role &&
                PathTo(target)==selector && Runtime(target)==runtime,"TARGET_CHANGED");
            LocalDocument();
        }
        Elements Check() {
            ValidateTarget();
            var nodes=Descendants(document);
            Require(nodes.Count()<=1024 && FocusState(nodes)==focus,"LOGICAL_FOCUS_CHANGED");
            return nodes;
        }
        int Expanded(Elements nodes) {
            Require(role=="Button" && target.Role()==50000 && target.Name()==caption &&
                    ((KeyboardNode)target).Focusable()==0,"UNSAFE_DISCLOSURE");
            Element summary=null, panel=null;
            int count=nodes.Count();
            for(int n=0;n<count;n++) {
                var node=nodes.At(n);
                if(node.Id()==parentId) {
                    Require(summary==null && Owned(node) && node.Role()==50000,"BAD_SUMMARY");
                    summary=node;
                } else if(node.Id()==panelId) {
                    Require(panel==null && Owned(node) && node.Role()==50026,"BAD_PANEL");
                    panel=node;
                }
            }
            Require(summary!=null && summary.Enabled()!=0 && summary.Offscreen()==0 &&
                    summary.Focused()==0,"BAD_SUMMARY");
            int state=Get<Expansion>(summary,10005).State();
            Require((state==0 && panel==null) || (state==1 && panel!=null && panel.Offscreen()==0),
                    "PANEL_STATE_MISMATCH");
            return state;
        }
        int Selected(Elements nodes) {
            Require(role=="ListItem" && parentId=="section-list","UNSAFE_SELECTION");
            Element list=null;
            for(int i=0;i<nodes.Count();i++) {
                var node=nodes.At(i);
                if(node.Id()!=parentId) continue;
                Require(list==null && Owned(node) && Role(node)=="List" && node.Enabled()!=0 &&
                        node.Offscreen()==0 && node.Focused()==0,"UNSAFE_SELECTION");
                list=node;
            }
            Require(list!=null,"UNSAFE_SELECTION");
            var container=Get<SingleList>(list,10001);
            var selected=container.Selection();
            Require(container.Multiple()==0 && selected.Count()==1,"SELECTION_CHANGED");
            var members=Descendants(list);
            string[] ids={"intro","part-one","part-two"};
            string[] labels={"Introduction","Part one","Part two"};
            var shape=new List<string>();
            shape.Add(Runtime(list));
            int active=-1, seen=0, matches=0;
            for(int i=0;i<members.Count();i++) {
                var e=members.At(i);
                if(e.Role()!=50007) continue;
                Require(seen<3 && Owned(e) && e.Id()==ids[seen] && e.Name()==labels[seen] &&
                        e.Focused()==0 && ((KeyboardNode)e).Focusable()==0 &&
                        e.Offscreen()==0 && e.Enabled()!=0,"UNSAFE_SELECTION");
                shape.Add(Runtime(e));
                if(client.Same(e,target)!=0) matches++;
                if(Get<SelectionInfo>(e,10010).Selected()!=0) {
                    Require(active==-1 && client.Same(e,selected.At(0))!=0 &&
                            (e.Id()==address || e.Id()==panelId),"SELECTION_CHANGED");
                    active=e.Id()==address ? 1 : 0;
                }
                seen++;
            }
            Require(active!=-1 && seen==3 && matches==1,"SELECTION_CHANGED");
            string observed=Hash(shape.ToArray());
            Require(options==null || observed==options,"SELECTION_CHANGED");
            options=observed;
            return active;
        }
        string Stamp(double value) {
            return Hash(Runtime(root),Runtime(document),runtime,path,action,selector,focus,options,
                        x.ToString("R",CultureInfo.InvariantCulture),value.ToString("R",CultureInfo.InvariantCulture));
        }
        public void Prepare(IntPtr hwnd,int owner,string expectedPath,string op,string id,string targetRole,
                            string location,string parent,string panel,string label,string suffix,
                            int requested,bool verifyOnly) {
            action=op; address=id; role=targetRole; selector=location; path=expectedPath;
            parentId=parent; panelId=panel; caption=label; desired=requested;
            Open(hwnd,owner);
            Require(document!=null,"SINGLE_DOCUMENT_REQUIRED");
            LocalDocument();
            var nodes=Descendants(document);
            int count=nodes.Count();
            Require(count<=1024,"TREE_TOO_LARGE");
            target=null;
            for(int n=-1;n<count;n++) {
                var item=n<0 ? document : nodes.At(n);
                if((item.Id()??"")!=id) continue;
                if(id=="" && (Role(item)!=role || !Owned(item) || PathTo(item)!=selector)) continue;
                Require(target==null,"CONTROL_NOT_UNIQUE");
                target=item;
            }
            Require(target!=null,"CONTROL_NOT_FOUND");
            runtime=Runtime(target);
            focus=FocusState(nodes);
            ValidateTarget();
            if(action=="chromium.append") {
                Require(role=="Edit" && id!="","UNSAFE_INPUT");
                text=new ClientSession();
                text.Prepare(hwnd,pid,path,"electron.append",id,selector,suffix,0,verifyOnly);
                Before=text.Before;
                Identity=Hash(Stamp(Before),text.Identity);
            } else if(action=="chromium.scroll") {
                Require(role=="Pane" || role=="Group" || role=="List" || role=="Document","UNSAFE_SCROLL");
                var scroll=Get<Scroll>(target,10004);
                x=scroll.X(); y=scroll.Y();
                Require(scroll.CanY()!=0 && 0<=y && y<=100,"SCROLL_UNAVAILABLE");
                if(!verifyOnly) Require((desired==1 && y<100)||(desired==-1 && y>0),"SCROLL_BOUNDARY");
                Before=y;
                Identity=Stamp(Before);
            } else if(action=="chromium.expand") {
                Require(id!="" && (desired==1 || desired==0),"UNSAFE_DISCLOSURE");
                Before=Expanded(nodes);
                if(!verifyOnly) Require(Before!=desired,"ALREADY_AT_TARGET");
                Identity=Stamp(Before);
            } else if(action=="chromium.select") {
                Before=Selected(nodes);
                Require(verifyOnly ? Before==1 : Before==0,"SELECTION_CHANGED");
                Identity=Stamp(Before);
            } else throw new InvalidOperationException("BAD_OPERATION");
        }
        public void Commit(string expected) {
            Require(Identity==expected,"PREVIEW_STALE");
            var nodes=Check();
            if(action=="chromium.append") text.Commit(text.Identity,0);
            else if(action=="chromium.scroll") {
                var scroll=Get<Scroll>(target,10004);
                Require(scroll.X()==x && scroll.Y()==y && scroll.CanY()!=0,"PREVIEW_STALE");
                scroll.Step(2,desired>0 ? 4 : 1);
            } else if(action=="chromium.expand") {
                Require(Expanded(nodes)==Before && Before!=desired,"PREVIEW_STALE");
                Get<Disclosure>(target,10000).Invoke();
            } else if(action=="chromium.select") {
                Require(Selected(nodes)==0 && Stamp(0)==expected,"SELECTION_CHANGED");
                Get<SelectionInfo>(target,10010).Select();
            } else throw new InvalidOperationException("BAD_OPERATION");
        }
        public bool StillUnfocused() {
            return !AutoFocus && Owned(target) && target.Focused()==0;
        }
        public void Verify() {
            var nodes=Check();
            if(action=="chromium.append") {
                text.Verify(0);
                After=text.After;
                PostIdentity=Hash(Stamp(After),text.PostIdentity);
            } else if(action=="chromium.scroll") {
                var scroll=Get<Scroll>(target,10004);
                After=scroll.Y();
                Require(scroll.X()==x && 0<=After && After<=100 && (After-y)*desired>0,"SCROLL_READBACK_FAILED");
                PostIdentity=Stamp(After);
            } else if(action=="chromium.expand") {
                After=Expanded(nodes);
                Require(After==desired,"PANEL_STATE_MISMATCH");
                PostIdentity=Stamp(After);
            } else if(action=="chromium.select") {
                After=Selected(nodes);
                Require(After==1,"SELECTION_NOT_VERIFIED");
                PostIdentity=Stamp(After);
            } else throw new InvalidOperationException("BAD_OPERATION");
        }
    }
}
