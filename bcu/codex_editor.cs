// Compiled with the UIAutomationCore declarations used by the fixed Electron adapter.
namespace ElectronNative {
    using System;
    using System.Collections.Generic;
    using System.Globalization;
    using System.Runtime.InteropServices;
    using System.Security.Cryptography;
    using System.Text;
    using System.Threading;
    using System.Text.RegularExpressions;

    [ComImport, Guid("fb377fbe-8ea6-46d5-9c73-6499642d3059"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface SubmitButton {void Invoke();}

    [ComVisible(true),ClassInterface(ClassInterfaceType.None)]
    public sealed class TextNotice : ITextNotice {
        int count;
        public int Count {get {return Interlocked.CompareExchange(ref count,0,0);}}
        public void Notify(IntPtr sender,int eventId){
            if(eventId==20015)Interlocked.Increment(ref count);
        }
    }

    public sealed class CodexEditor {
        const int Button=50000,Edit=50004,Document=50030,Group=50026,Toolbar=50021;
        Client client;
        Element root,doc,editor,group,primary;
        int pid;
        string title,stamp,source,proposed,raw,logic,secret,operation,initialIdentity,origin;
        public bool AutoFocus {get {return client.AutoFocus()!=0;}}
        public bool Focused, Busy, SendEnabled, Attempted, Changed, Verified, Sent, Matches, PendingReadback;
        bool submitStructure;
        string toolbarSeal;
        TextNotice notices;
        Element observedEditor;
        int initialNotices;
        public bool TextEvent {get {return notices!=null && notices.Count!=initialNotices;}}
        public int Length, NextLength, Selections;
        public string Seal,PostSeal,OriginalSeal,Stage,SelectionState;
        public bool SelectionBlocked {get {return SelectionState=="range"||SelectionState=="unverified";}}
        public bool Reconnected;
        public CodexEditor(){Connect();}
        void Connect() {
            client=(Client)new CUIAutomation8();
            client.SetAutoFocus(0); client.SetConnectionTimeout(3000); client.SetTransactionTimeout(2600);
            Check(!AutoFocus,"AUTO_FOCUS_UNSAFE");
        }
        static void Check(bool ok,string code){ if(!ok)throw new InvalidOperationException(code); }
        static string Safe(string val){return val??"";}
        static bool Is(string value,params string[] allowed){return Array.IndexOf(allowed,value)>=0;}
        static T Get<T>(Element node,int id) {
            Guid guid=typeof(T).GUID;
            T provider=(T)node.PatternAs(id,ref guid);
            Check(provider!=null,"COMPOSER_PATTERN_MISSING");
            return provider;
        }
        bool Owned(Element e){
            return e!=null && e.ProcessId()==pid && e.Password()==0 && e.Framework()=="Chrome";
        }
        static string Id(Element e){
            int[] ids=e.RuntimeId();Check(ids!=null&&ids.Length>=2,"COMPOSER_NO_RUNTIME_ID");
            return String.Join(",",ids);
        }
        static string Normal(string value) {
            return Safe(value).Replace("\r\n","\n").Replace("\r","\n");
        }
        string Sign(params string[] rawValues){
            using(var mac=new HMACSHA256(Convert.FromBase64String(secret))){
                return BitConverter.ToString(mac.ComputeHash(Encoding.UTF8.GetBytes(String.Join("\0",rawValues))))
                    .Replace("-","").ToLowerInvariant();
            }
        }
        Elements Role(Element e,int role){return e.All(4,client.Property(30003,role));}
        Element Parent(Element node){return client.ControlWalker().Parent(node);}
        static bool HasClass(Element e,string token){
            return Array.IndexOf(Safe(e.ClassName()).Split(' '),token)>=0;
        }
        static bool PrimaryClass(Element e){return HasClass(e,"size-token-button-composer");}
        static bool ComposerLabel(Element e){
            return Is(e.Name(),"Work with Codex","与 Codex 协作","与 Codex 合作","使用 Codex 工作","使用 Codex");
        }
        static bool SendLabel(string name){
            return Is(name,"Send","Send message","Submit","Submit message","发送","发送消息","提交","提交消息");
        }
        static bool BusyLabel(string name){
            return Is(name,"Stop","Stop generation","Stop generating","Stop response","Interrupt","Queue",
                "Queue message","Steer","停止","停止生成","中断","排队","加入队列","排队发送");
        }
        void Host(){
            Check(!AutoFocus && root.ProcessId()==pid && root.Enabled()!=0 && root.Offscreen()==0,"HOST_CHANGED");
            Check(doc!=null && Owned(doc) && doc.Name()==title && doc.Offscreen()==0,"THREAD_TITLE_CHANGED");
            Check(Get<Value>(doc,10002).Current()==origin,"THREAD_DOCUMENT_CHANGED");
        }
        void Locate(){
            Stage="document";
            var docs=Role(root,Document);
            // A newly exposed Chromium accessibility tree can start empty.
            // Wait only for initial read-only discovery, never after a write.
            for(int n=0;!Attempted && initialIdentity==null && docs.Count()==0 && n<10;n++){
                Thread.Sleep(90); DraftGuard.Check(); docs=Role(root,Document);
            }
            Check(docs.Count()>0 && docs.Count()<=8,"DOCUMENT_UNAVAILABLE");
            doc=null;
            for(int i=0;i<docs.Count();i++){
                var item=docs.At(i);
                if(!Owned(item)||item.Offscreen()!=0||item.Name()!=title)continue;
                Check(doc==null,"AMBIGUOUS_THREAD");
                doc=item;
            }
            Check(doc!=null,"THREAD_NOT_VISIBLE");
            Host();
            Stage="heading";
            var titles=doc.All(4,client.Property(30005,title));
            Check(titles.Count()<=18,"AMBIGUOUS_THREAD");
            int heading=0;
            for(int i=0;i<titles.Count();i++){
                var item=titles.At(i);
                if(item.Role()!=Button||!Owned(item)||item.Offscreen()!=0)continue;
                var bar=Parent(item);
                if(Owned(bar)&&bar.Role()==Toolbar && bar.Offscreen()==0)heading++;
            }
            Check(heading==1,"THREAD_HEADING_UNVERIFIED");
            Stage="editor";
            var edits=Role(doc,Edit);
            Check(edits.Count()<=16,"AMBIGUOUS_COMPOSER");
            editor=null;
            for(int i=0;i<edits.Count();i++){
                var e=edits.At(i);
                if(!Owned(e)||!HasClass(e,"ProseMirror")||!ComposerLabel(e)||e.Offscreen()!=0)continue;
                Check(editor==null,"AMBIGUOUS_COMPOSER");
                editor=e;
            }
            Check(editor!=null && editor.Enabled()!=0,"COMPOSER_NOT_VISIBLE");
            group=Parent(editor);
            Check(Owned(group)&&group.Role()==Group&&group.Offscreen()==0,"COMPOSER_GROUP_UNVERIFIED");
            Check(Role(group,Edit).Count()==1,"AMBIGUOUS_COMPOSER");
            Stage="controls";
            Tools();
        }
        void Tools(){
            var buttons=Role(group,Button);
            var controls=new List<string>();
            int attach=0,mic=0;
            primary=null;
            Busy=false;SendEnabled=false;submitStructure=true;
            Check(buttons.Count()>=3 && buttons.Count()<=12,"COMPOSER_TOOLBAR_UNVERIFIED");
            for(int i=0;i<buttons.Count();i++){
                var b=buttons.At(i);
                Check(Owned(b),"COMPOSER_TOOLBAR_UNVERIFIED");
                string name=Safe(b.Name());
                controls.Add(Sign(Id(b),name,b.Enabled().ToString(),b.Offscreen().ToString()));
                Check(!Regex.IsMatch(name,@"(?i)(remove|discard|detach|clear attachment|delete attachment|cancel upload|close attachment|删除附件|移除|清除上下文|取消上传|移去)"),"ATTACHMENT_OR_CONTEXT");
                if(BusyLabel(name))Busy=true;
                if(b.Offscreen()!=0){submitStructure=false;continue;}
                if(HasClass(b,"h-token-button-composer")){
                    if(Is(name,"Add files and more","添加文件等","添加文件及更多","添加文件和更多内容"))attach++;
                    else if(Is(name,"Dictate","听写","语音听写"))mic++;
                    else if(!Is(name,"Change permissions","更改权限") &&
                            !Regex.IsMatch(name,@"^(?:GPT-|gpt-|o[0-9])[\w. \-\u00a0]{1,64}$"))
                        submitStructure=false;
                }
                else if(PrimaryClass(b)){
                    Check(primary==null,"AMBIGUOUS_PRIMARY_BUTTON");
                    primary=b;
                } else submitStructure=false;
            }
            Check(attach==1&&mic==1&&primary!=null,"COMPOSER_TOOLBAR_UNVERIFIED");
            toolbarSeal=Sign(controls.ToArray());
            // In a transition the progress indicator may be visible before
            // the primary button has changed from Send to Stop or Steer.
            foreach(string text in new string[]{"Working","正在工作","处理中","正在处理"}){
                var progress=group.All(4,client.Property(30005,text));
                for(int i=0;i<progress.Count();i++){
                    var n=progress.At(i);
                    if(n.Role()!=50020||n.Offscreen()!=0)continue;
                    var p=Parent(n);
                    if(Owned(p)&&(p.Role()==50033||p.Role()==Group)&&HasClass(p,"select-none"))Busy=true;
                }
            }
            string label=primary.Name();
            Check(BusyLabel(label)||SendLabel(label)||Is(label,"Start voice mode","Start voice chat","Voice mode","Start voice conversation","启动语音模式","开始语音聊天"),"UNKNOWN_PRIMARY_BUTTON");
            if(buttons.Count()>5)submitStructure=false;
            SendEnabled=!Busy&&SendLabel(label)&&primary.Enabled()!=0&&primary.Offscreen()==0;
        }
        void CheckSubmitStructure(){
            // A local chip or upload can change the task even if the visible
            // string matches. Accept plain editor and reviewed tool descendants.
            Check(submitStructure,"UNVERIFIED_SUBMIT_CONTROLS");
            var nodes=group.All(4,(Condition)client.TrueCondition());
            int meters=0;
            Check(nodes.Count()<=320,"ATTACHMENT_OR_CONTEXT");
            for(int i=0;i<nodes.Count();i++){
                var n=nodes.At(i);
                Check(Owned(n),"ATTACHMENT_OR_CONTEXT");
                if(n.Role()==Button||n.Role()==Edit||n.Role()==Group||n.Role()==50033)continue;
                // The built-in context budget meter is a passive sibling
                // of the toolbar buttons. It is never an invocation target.
                if(n.Role()==50006 && n.Focusable()==0 && n.Offscreen()==0 &&
                   HasClass(n,"text-codex-description") && HasClass(n,"inline-flex") &&
                   Regex.IsMatch(Safe(n.Name()),@"\AContext usage: (?:100|[0-9]{1,2})%\z") &&
                   client.Same(Parent(n),group)!=0 && n.Pattern(10000)==null){
                    Check(++meters==1,"ATTACHMENT_OR_CONTEXT");
                    continue;
                }
                bool inKnown=false;
                for(int k=0;k<9;k++){
                    n=Parent(n);
                    if(n==null||client.Same(n,group)!=0)break;
                    if(n.Role()==Button||client.Same(n,editor)!=0){inKnown=true;break;}
                }
                Check(inKnown,"ATTACHMENT_OR_CONTEXT");
            }
            foreach(var name in new string[]{"Stop","Stop generation","Stop generating","Stop response",
                    "Interrupt","Queue","Queue message","Steer","停止","停止生成","中断","排队","加入队列","排队发送"}){
                var found=doc.All(4,client.Property(30005,name));
                for(int j=0;j<found.Count();j++){
                    var b=found.At(j);
                    if(b.Role()==Button && b.Enabled()!=0 && b.Offscreen()==0)throw new InvalidOperationException("THREAD_BUSY");
                }
            }
        }
        void VerifyFlat(){
            var all=editor.All(4,(Condition)client.TrueCondition());
            Check(all.Count()<=300,"COMPLEX_DRAFT");
            for(int i=0;i<all.Count();i++){
                var e=all.At(i);
                Check(Owned(e)&&(e.Role()==50020||e.Role()==Group||e.Role()==50033),"COMPLEX_DRAFT");
                string role=Safe(e.AriaRole());
                Check(!Is(role,"link","img","button","textbox","combobox","listbox","option"),"COMPLEX_DRAFT");
            }
        }
        static bool Plain(string value){
            return value!=null && value.Length<=8192 &&
                !Regex.IsMatch(value,@"[\x00-\x09\x0b-\x1f\x7f\ufffc\u2028\u2029\u202a-\u202e\u2066-\u2069]");
        }
        static void PlainStyle(Span range){
            object font=range.Attribute(40005), weight=range.Attribute(40007),
                color=range.Attribute(40008),hidden=range.Attribute(40013),italic=range.Attribute(40014),
                strike=range.Attribute(40026),under=range.Attribute(40030);
            Check(font is string && !String.IsNullOrWhiteSpace((string)font) &&
                weight is int && (int)weight>0 && (int)weight<600 && color is int &&
                hidden is bool && !(bool)hidden && italic is bool && !(bool)italic &&
                strike is int && (int)strike==0 && under is int && (int)under==0,
                "MIXED_OR_HIDDEN_DRAFT");
        }
        static bool Unambiguous(string value){
            return value.Length==0 || (!String.IsNullOrWhiteSpace(value)
                && value.Trim()==value && !Regex.IsMatch(value,@"  | \n|\n |\u00A0"));
        }
        int ReadSelection(Text txt,Span entire){
            // Some Chromium builds expose a range outside an unfocused editor.
            // A bad range must block mutation, not erase independent text evidence.
            Selections=-1;
            SelectionState="unverified";
            try {
                var ranges=txt.Selection();
                if(ranges==null)return -1;
                Selections=ranges.Count();
                if(Selections==0 && !Focused){SelectionState="not_exposed";return -1;}
                if(Selections!=1)return -1;
                var sel=ranges.At(0);
                int distance=sel.Distance(0,sel,1);
                if(raw=="\n" && (distance==0 || Normal(sel.GetText(3))=="\n")){
                    SelectionState="placeholder";
                    return -1;
                }
                if(distance>0)return -1;
                if(distance<0){SelectionState="range";return -1;}
                // A caret in Chromium's text leaf can compare *after* the
                // editor end even at the last valid character. First prove
                // ownership, then require both halves to reproduce the draft.
                var enclosing=sel.Enclosing();
                bool within=false;
                for(int depth=0;depth<8 && enclosing!=null;depth++){
                    if(!Owned(enclosing))return -1;
                    if(client.Same(enclosing,editor)!=0){within=true;break;}
                    int role=enclosing.Role();
                    if(role!=50020 && role!=Group && role!=50033)return -1;
                    enclosing=Parent(enclosing);
                }
                if(!within)return -1;
                var prefix=entire.Copy();
                prefix.EndAt(1,sel,0);
                var suffix=entire.Copy();
                suffix.EndAt(0,sel,1);
                string data=prefix.GetText(8193),tail=suffix.GetText(8193);
                if(data==null||tail==null)return -1;
                string left=Normal(data);
                if(raw!=left+Normal(tail) ||
                   RichBoundaries.Check(raw,left.Length,left.Length)!="")return -1;
                SelectionState="caret";
                return left.Length;
            } catch(COMException){return -1;}
        }
        void RequireWritableSelection(){
            Check(SelectionState!="range","COMPOSER_HAS_SELECTION");
            Check(Selections<=1,"COMPOSER_SELECTION_AMBIGUOUS");
            Check(!SelectionBlocked,"COMPOSER_CARET_UNVERIFIED");
        }
        void Read(){
            Stage="draft";
            Host();
            Check(Owned(editor)&&editor.Enabled()!=0&&editor.Offscreen()==0&&ComposerLabel(editor)
                  &&HasClass(editor,"ProseMirror")&&client.Same(Parent(editor),group)!=0,
                  "COMPOSER_CHANGED");
            VerifyFlat();
            var value=Get<Value>(editor,10002);
            Check(value.ReadOnly()==0,"READ_ONLY_DRAFT");
            string valueText=value.Current();
            Check(valueText!=null,"DRAFT_READBACK_CONFLICT");
            raw=Normal(valueText);
            Check(Plain(raw),"UNSUPPORTED_DRAFT");
            var txt=Get<Text>(editor,10014);
            var entire=txt.Entire();
            string bodyText=entire.GetText(8193),legacyText=Get<Legacy>(editor,10018).Current();
            Check(bodyText!=null&&legacyText!=null,"DRAFT_READBACK_CONFLICT");
            string body=Normal(bodyText);
            string legacy=Normal(legacyText);
            Check(raw==legacy&&raw==body,"DRAFT_READBACK_CONFLICT");
            if(raw.Length>0 && raw!="\n") PlainStyle(entire);
            Focused=editor.Focused()!=0;
            int caret=ReadSelection(txt,entire);
            source=raw=="\n"?"":raw;
            Check(Unambiguous(source),"AMBIGUOUS_WHITESPACE");
            Check(source!=""||!SendEnabled,"DRAFT_READBACK_CONFLICT");
            // A native Invoke on a focused, enabled submit button may move the
            // logical focus out of the editor when the form clears its draft.
            if(Focused||!submitStructure||SelectionBlocked)SendEnabled=false;
            Length=source.Length;
            logic=String.Join(".",editor.Focused(),doc.Focused(),root.Focused());
            stamp=Sign(title,origin,pid.ToString(),Id(root),Id(doc),Id(group),Id(editor));
            Seal=Sign(stamp,logic,raw,toolbarSeal,SelectionState,Selections.ToString(),caret.ToString(),Busy.ToString(),
                      Id(primary),primary.Name(),primary.Enabled().ToString());
        }
        public void Open(IntPtr hwnd,int owner,string caption,string address,string key){
            Check(!Attempted && initialIdentity==null && operation==null,"INVALID_PHASE");
            pid=owner;title=caption;secret=key;origin=address;
            string observedRoot=null;
            for(;;){
                DraftGuard.Check();
                Stage="connect";
                try {
                    root=client.FromHandle(hwnd);
                    Check(root!=null&&root.Handle()==hwnd&&root.ProcessId()==pid&&
                          root.ClassName()=="Chrome_WidgetWin_1","HOST_CHANGED");
                    string actualRoot=Id(root);
                    Check(observedRoot==null || observedRoot==actualRoot,"HOST_CHANGED");
                    observedRoot=actualRoot;
                    Locate(); Read();
                    initialIdentity=stamp;
                    return;
                } catch(Exception e){
                    // Only the passive initial discovery can reacquire a client.
                    // Never retry Plan, Confirm, Observe, SetValue or Invoke.
                    if(!(e is COMException || e is TimeoutException))throw;
                    uint hr=unchecked((uint)e.HResult);
                    bool transient=hr==0x80040201U || hr==0x80131505U || hr==0x8001010AU;
                    if(Reconnected || !transient)throw new InvalidOperationException(
                        Stage=="connect"?"COMPOSER_CONNECTION_UNAVAILABLE":"COMPOSER_READ_UNAVAILABLE");
                    Reconnected=true;
                    DraftGuard.Check();
                    Thread.Sleep(100);
                    DraftGuard.Check();
                    Connect();
                }
            }
        }
        public void Plan(string action,string text,string find){
            Stage="plan";
            operation=action;
            proposed=source;
            if(action=="status"){
                Matches=text.Length>0 && source==text;
                NextLength=Length;
                if(SendEnabled){
                    try {CheckSubmitStructure();}
                    catch(InvalidOperationException e){
                        if(!Is(e.Message,"THREAD_BUSY","ATTACHMENT_OR_CONTEXT","UNVERIFIED_SUBMIT_CONTROLS"))throw;
                        if(e.Message=="THREAD_BUSY")Busy=true;
                        SendEnabled=false;
                    }
                }
                return;
            }
            if(action=="submit")Check(!Busy,"THREAD_BUSY");
            RequireWritableSelection();
            Check(Plain(text)&&Plain(find),"UNSUPPORTED_TEXT");
            if(action=="fill"){
                Check(source.Length==0,"DRAFT_NOT_EMPTY");
                proposed=text;
            } else if(action=="append"){
                proposed=source+text;
                Check(RichBoundaries.Check(proposed,source.Length,source.Length)=="","INVALID_CHARACTER_BOUNDARY");
            } else if(action=="edit"||action=="delete"){
                int at=source.IndexOf(find,StringComparison.Ordinal);
                Check(find.Length>0&&at>=0,"PHRASE_NOT_FOUND");
                Check(source.LastIndexOf(find,StringComparison.Ordinal)==at,"PHRASE_NOT_UNIQUE");
                Check(RichBoundaries.Check(source,at,at+find.Length)=="","INVALID_CHARACTER_BOUNDARY");
                proposed=source.Substring(0,at)+text+source.Substring(at+find.Length);
                Check(RichBoundaries.Check(proposed,at,at+text.Length)=="","INVALID_CHARACTER_BOUNDARY");
            } else if(action=="submit"){
                Check(text==source && !String.IsNullOrWhiteSpace(text),"DRAFT_MISMATCH");
                Check(!Focused,"FOCUSED_SUBMIT_UNSAFE");
                CheckSubmitStructure();
                Check(SendEnabled,"SUBMIT_UNAVAILABLE");
                proposed="";
            } else {throw new InvalidOperationException("INVALID_OPERATION");}
            Check(Plain(proposed)&&Unambiguous(proposed),"UNSUPPORTED_TEXT");
            Check(proposed!=source,"NO_CHANGE");
            NextLength=proposed.Length;
            Changed=true;
        }
        [DllImport("kernel32.dll")] static extern ulong GetTickCount64();
        public void StopListening(){
            var target=observedEditor;
            if(target==null)return;
            observedEditor=null;
            client.Unsubscribe(20015,target,notices);
        }
        public void Confirm(string expected,ulong deadline){
            Stage="compare";
            Check(GetTickCount64()<deadline,"INVALID_OR_EXPIRED_PLAN");
            Check(expected==Seal,"COMPOSER_PREVIEW_STALE");
            if(operation!="submit"){
                // Subscribe to the exact editor only. A text event schedules
                // observation. It is never proof that a write succeeded.
                notices=new TextNotice();
                client.Subscribe(20015,editor,1,IntPtr.Zero,notices);
                observedEditor=editor;
                initialNotices=notices.Count;
            }
            var before=Seal;
            Locate(); Read();
            RequireWritableSelection();
            Check(before==Seal && expected==Seal && stamp==initialIdentity,"COMPOSER_PREVIEW_STALE");
            if(operation=="submit"){
                Check(!Busy&&SendEnabled && source.Length>0,"THREAD_BUSY");
                CheckSubmitStructure();
                var click=Get<SubmitButton>(primary,10000);
                Check(SendLabel(primary.Name())&&primary.Enabled()!=0&&Normal(Get<Value>(editor,10002).Current())==raw,"COMPOSER_PREVIEW_STALE");
                DraftGuard.BeforeWrite(Focused);
                Check(GetTickCount64()<deadline,"INVALID_OR_EXPIRED_PLAN");
                Attempted=true;
                click.Invoke();
            } else {
                var value=Get<Value>(editor,10002);
                Check(value.ReadOnly()==0&&Normal(value.Current())==raw && Owned(editor),"COMPOSER_PREVIEW_STALE");
                DraftGuard.BeforeWrite(Focused);
                Check(!TextEvent,"COMPOSER_PREVIEW_STALE");
                Check(GetTickCount64()<deadline,"INVALID_OR_EXPIRED_PLAN");
                Attempted=true;
                value.Set(proposed);
            }
        }
        public void Observe(){
            string previousFocus=logic;
            string original=source;
            bool onlyOriginal=operation!="submit";
            int matches=0;
            // Give this editor's provider a chance to publish its new snapshot.
            // Other providers may not emit a notice, so the wait is bounded.
            for(int poll=0;notices!=null && !TextEvent && poll<16;poll++){
                Thread.Sleep(30);
                DraftGuard.Check();
            }
            for(int round=0;round<18;round++){
                Thread.Sleep(65);
                DraftGuard.Check();
                Locate(); Read();
                Check(stamp==initialIdentity,"COMPOSER_CHANGED");
                Check(logic==previousFocus,"LOGICAL_FOCUS_CHANGED");
                if(source!=original)onlyOriginal=false;
                if(source==proposed && (operation!="submit"||!SendEnabled)){
                    matches++;
                    if(matches>=2){
                        PostSeal=Seal;
                        Verified=true;
                        Sent=operation=="submit";
                        return;
                    }
                } else matches=0;
            }
            // A live editor can accept SetValue while this client keeps
            // receiving the original UIA snapshot. Never repeat the write.
            // A fresh client can prove the requested body without receiving it.
            if(onlyOriginal && Attempted && source!=proposed){
                PendingReadback=true;
                PostSeal=Sign("pending-draft",initialIdentity,previousFocus,proposed);
                OriginalSeal=Sign("pending-draft",initialIdentity,previousFocus,original);
                return;
            }
            throw new InvalidOperationException("DRAFT_VERIFICATION_FAILED");
        }
        public void VerifyPending(string expected,string original){
            Check(!Attempted && operation==null && expected!=original,"INVALID_PHASE");
            ulong until=GetTickCount64()+2800;
            for(int round=0;;round++){
                string actual=Sign("pending-draft",stamp,logic,source);
                if(expected==actual)break;
                // Only the sealed pre-edit snapshot permits more observation.
                // Never wait through a third value or a change of owner.
                Check(actual==original && round<17 && GetTickCount64()<until,
                      "INDEPENDENT_READBACK_MISMATCH");
                Thread.Sleep(145);
                DraftGuard.Check();
                Locate(); Read();
            }
            string stable=Seal;
            Thread.Sleep(100);
            DraftGuard.Check();
            Locate(); Read();
            Check(stable==Seal && stamp==initialIdentity &&
                  expected==Sign("pending-draft",stamp,logic,source),"INDEPENDENT_READBACK_MISMATCH");
            Verified=true;
        }
        public void Verify(string expected){
            Check(expected==Seal,"INDEPENDENT_READBACK_MISMATCH");
            Verified=true;
        }
    }
}
