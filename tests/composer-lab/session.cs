// This file follows the repository's ElectronNative interface declarations.
    public sealed class DraftProbe {
        Client client;
        Element root, doc, target;
        int owner;
        string path;
        public bool AutoFocus {get {return client.AutoFocus()!=0;}}
        public string Before {get;private set;}
        public string ValueNow {get;private set;}
        public string LegacyNow {get;private set;}
        public string TextNow {get;private set;}
        public int SelectionCount {get;private set;}
        public int RoleId {get;private set;}
        public string Aria {get;private set;}
        public bool Focused {get;private set;}
        public bool DocumentFocus {get;private set;}
        public bool ReadOnly {get;private set;}
        public bool Attempted {get;private set;}
        public string ControlClass {get;private set;}
        public string InputId {get;private set;}
        public bool AtEnd {get;private set;}
        public bool Collapsed {get;private set;}
        public string FontType {get;private set;}
        public string Weight {get;private set;}
        public string ChildRoles {get;private set;}
        public DraftProbe(){
            client=(Client)new CUIAutomation8();
            client.SetAutoFocus(0);
            client.SetConnectionTimeout(1500);
            client.SetTransactionTimeout(2200);
            Check(!AutoFocus,"AUTO_FOCUS_UNSAFE");
        }
        static void Check(bool ok,string code){
            if(!ok) throw new InvalidOperationException(code);
        }
        static T Optional<T>(Element node,int type) where T:class {
            try {var id=typeof(T).GUID;return node.PatternAs(type,ref id) as T;}catch(COMException){return null;}
        }
        static T Required<T>(Element node,int type) where T:class {
            var p=Optional<T>(node,type);Check(p!=null,"PATTERN_MISSING");return p;
        }
        string Source(){
            var uri=new Uri(Required<Value>(doc,10002).Current());
            Check(uri.IsFile&&!uri.IsUnc&&uri.Host=="","UNEXPECTED_URI");
            return Path.GetFullPath(uri.LocalPath);
        }
        bool Owned(Element n){
            return n!=null&&n.ProcessId()==owner&&n.Password()==0&&n.Framework()=="Chrome";
        }
        Elements Tree(Element e){
            var nodes=e.All(4,(Condition)client.TrueCondition());
            Check(nodes.Count()<=120,"TREE_TOO_LARGE");
            return nodes;
        }
        public void Start(IntPtr hwnd,int pid,string document,string id){
            Check(Regex.IsMatch(id,@"^(short|box|editable|bare|pm)$"),"INVALID_SAMPLE");
            owner=pid;path=document;InputId=id;
            root=client.FromHandle(hwnd);
            Check(root.ProcessId()==owner&&root.Handle()==hwnd,"BAD_WINDOW");
            for(int k=0;k<12&&doc==null;k++){
                if(k>0)System.Threading.Thread.Sleep(100);
                var all=Tree(root);
                for(int i=0;i<all.Count();i++){
                    var e=all.At(i);
                    if(e.Role()!=50030)continue;
                    Check(doc==null&&Owned(e),"AMBIGUOUS_DOCUMENT");doc=e;
                }
            }
            Check(doc!=null&&Source().Equals(path,StringComparison.OrdinalIgnoreCase),"NOT_SYNTHETIC_DOCUMENT");
            var controls=Tree(doc);
            for(int i=0;i<controls.Count();i++){
                var e=controls.At(i);
                if(e.Id()!=id)continue;
                Check(target==null&&Owned(e),"AMBIGUOUS_CONTROL");target=e;
            }
            Check(target!=null,"MISSING_CONTROL");
            ControlClass=target.ClassName();RoleId=target.Role();Aria=target.AriaRole();
            Probe();
            Before=ValueNow;
        }
        public void Probe(){
            Check(!AutoFocus&&Owned(target)&&target.Id()==InputId&&target.Enabled()!=0&&target.Offscreen()==0,
                "CONTROL_UNAVAILABLE");
            Check(Source().Equals(path,StringComparison.OrdinalIgnoreCase),"DOCUMENT_CHANGED");
            var v=Optional<Value>(target,10002);
            ValueNow=v==null?null:v.Current();ReadOnly=v==null||v.ReadOnly()!=0;
            var l=Optional<Legacy>(target,10018);
            LegacyNow=l==null?null:l.Current();
            var t=Optional<Text>(target,10014);
            SelectionCount=-1;TextNow=null;AtEnd=false;Collapsed=false;
            if(t!=null){
                var ts=t.Selection();
                SelectionCount=ts==null?0:ts.Count();
                var body=t.Entire();
                var weight=body.Attribute(40007);
                var font=body.Attribute(40005);
                Weight=weight is int?weight.ToString():"unknown";
                FontType=font is string?"single":"unknown";
                var children=Tree(target);
                var kinds=new List<string>();
                for(int k=0;k<children.Count();k++){
                    var item=children.At(k);
                    kinds.Add(item.Role()+":"+item.AriaRole());
                }
                ChildRoles=String.Join(",",kinds);
                TextNow=body.GetText(512);
                if(SelectionCount==1){
                    var range=ts.At(0);
                    Collapsed=range.Distance(0,range,1)==0;
                    AtEnd=Collapsed&&range.Distance(1,body,1)==0;
                }
            }
            Focused=target.Focused()!=0;DocumentFocus=doc.Focused()!=0;
        }
        public void SetSample(string expected,string wanted){
            Probe();
            Check(Before==expected&&ValueNow==expected,"OLD_CONTENT_DIFFERS");
            Check(!ReadOnly&&RoleId==50004,"READ_ONLY_OR_WRONG_ROLE");
            var v=Required<Value>(target,10002);
            Check(v.Current()==expected,"STALE_TEXT");
            Attempted=true;
            v.Set(wanted);
        }
    }
}
