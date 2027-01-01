"""Optional desktop front end. No tray service, global hooks or automatic submissions."""
import os
from pathlib import Path
import subprocess
import sys
import tomllib
import tkinter as tk
from tkinter import ttk


BG="#f3f5f8"
INK="#172638"
SUB="#556779"
ACCENT="#115b61"
TINT="#dff3ec"
NAMES={"vscode.diagnostics":"VS Code 代码检查", "blender.inspect":"Blender 工程统计"}
STATES={"queued":"排队中","running":"处理中","succeeded":"已完成","failed":"失败",
        "cancelled":"已取消","timed_out":"已超时"}


def load_config():
    home=Path(os.environ.get("CODEX_HOME", Path.home()/".codex"))
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from bcu_profile import read_service
    cfg=read_service(home)
    if not cfg.get("enabled",True):
        raise ValueError("服务未启用")
    for key in ("BCU_VSCODE_EXE","BCU_BLENDER_EXE","BCU_BLENDER_ROOT"):
        os.environ[key]=cfg["env"].get(key,"")


def summary(record):
    data=record.get("result",{})
    if "error" in data:
        return data["error"]
    if not data.get("ok"):
        return STATES.get(record.get("state"), "无结果")
    c=data["counts"]
    if "objects" in c:
        return f"场景 {c['scenes']}    对象 {c['objects']}    集合 {c['collections']}    材质 {c['materials']}    摄像机 {c['cameras']}"
    base=f"错误 {c['error']}    警告 {c['warning']}    信息 {c['information']}    提示 {c['hint']}"
    lines=[f"第 {i['line']} 行，第 {i['column']} 列    {i['severity']}    {i['code'] or ''}" for i in data.get("issues",[])]
    return "\n".join([base]+lines)


class Board:
    def __init__(self,root,api):
        self.api=api
        self.root=root
        root.title("Better Computer Use  ·  后台工作台")
        root.geometry("970x695")
        root.minsize(855,605)
        root.configure(bg=BG)
        root.option_add("*Font",("Microsoft YaHei UI",10))
        style=ttk.Style(root)
        style.theme_use("clam")
        style.configure("Treeview",rowheight=32,background="white",fieldbackground="white",borderwidth=0,
                        font=("Microsoft YaHei UI",10),foreground=INK)
        style.configure("Treeview.Heading",background="#e6ecf0",borderwidth=0,padding=6,
                        foreground=INK,font=("Microsoft YaHei UI",9,"bold"))
        style.map("Treeview",background=[("selected",TINT)],foreground=[("selected",ACCENT)])
        top=tk.Frame(root,bg=INK,padx=24,pady=15)
        top.pack(fill="x")
        tk.Label(top,text="BCU   /   后台工作台",bg=INK,fg="white",font=("Microsoft YaHei UI",16,"bold")).pack(side="left")
        tk.Label(top,text="本地任务    ·    不接管键鼠",bg=INK,fg="#abdccc").pack(side="right")
        content=tk.Frame(root,bg=BG,padx=24,pady=16)
        content.pack(fill="both",expand=True)
        content.columnconfigure(0,weight=4)
        content.columnconfigure(1,weight=5)
        content.rowconfigure(0,weight=1)
        content.rowconfigure(1,weight=1)
        def panel(row,col,title,span=1):
            p=tk.Frame(content,bg="white",padx=16,pady=12)
            p.grid(row=row,column=col,rowspan=span,sticky="nsew",padx=(0,12) if not col else 0,pady=(0,12))
            tk.Label(p,text=title,bg="white",fg=INK,font=("Microsoft YaHei UI",12,"bold")).pack(anchor="w",pady=(0,9))
            return p
        def btn(p,label,cmd):
            b=tk.Button(p,text=label,command=cmd,relief="flat",borderwidth=0,fg="white",bg=ACCENT,
                        activebackground="#277578",activeforeground="white",pady=5,padx=16)
            b.pack(anchor="w",pady=(9,0))
            return b
        left=panel(0,0,"01    VS Code  ·  代码诊断")
        self.lang=ttk.Combobox(left,state="readonly",values=("json","typescript","javascript"),width=15)
        self.lang.current(0)
        self.lang.pack(anchor="w")
        self.code=tk.Text(left,height=5,width=32,bg="#f5f8fa",fg=INK,padx=9,pady=8,font=("Consolas",11),relief="flat")
        self.code.pack(fill="both",expand=True,pady=(8,0))
        btn(left,"检查代码片段",self.diagnose)
        bottom=panel(1,0,"02    Blender  ·  工程统计")
        tk.Label(bottom,text="仅读取工作目录中的 .blend 文件",fg=SUB,bg="white").pack(anchor="w")
        self.name=ttk.Entry(bottom,width=26)
        self.name.pack(fill="x",pady=(9,0))
        btn(bottom,"读取工程统计",self.inspect)
        tk.Label(bottom,text="只输入文件名，不改动原工程。",fg=SUB,bg="white").pack(anchor="w",pady=(8,0))
        right=panel(0,1,"本窗口任务",2)
        self.jobs=ttk.Treeview(right,columns=("kind","status","time"),show="headings",selectmode="browse",height=6)
        for key,title,width in (("kind","应用",160),("status","状态",90),("time","耗时",82)):
            self.jobs.heading(key,text=title)
            self.jobs.column(key,width=width,minwidth=58,anchor="w")
        self.jobs.pack(fill="both",expand=True)
        self.jobs.bind("<<TreeviewSelect>>",self.details)
        self.cancel=btn(right,"取消排队",self.cancel_selected)
        self.cancel.configure(state="disabled")
        self.report=tk.Text(right,height=6,width=40,state="disabled",wrap="word",relief="flat",
                            bg="#f5f8fa",fg=INK,padx=10,pady=8)
        self.report.pack(fill="both",expand=True,pady=(10,0))
        self.state=tk.StringVar(value="同类任务依次处理，不同应用可并行。只显示本窗口提交的任务。")
        tk.Label(root,textvariable=self.state,bg=BG,fg=SUB,anchor="w",padx=24,pady=10).pack(fill="x")
        self.refresh()

    def diagnose(self):
        self.submit("vscode.diagnostics",{"language":self.lang.get(),"source":self.code.get("1.0","end-1c")})

    def inspect(self):
        self.submit("blender.inspect",{"file":self.name.get().strip()})

    def submit(self,kind,params):
        r=self.api.workbench_submit(kind,params)
        if not r["ok"]:
            self.state.set("未提交  ·  "+r["error"])
            return
        self.state.set("已提交    "+NAMES[kind])
        self.draw()
        self.jobs.selection_set(r["job_id"])

    def cancel_selected(self):
        if self.jobs.selection():
            r=self.api.workbench_cancel(self.jobs.selection()[0])
            self.state.set("已取消" if r.get("ok") else "任务已经开始或结束")
            self.draw()

    def details(self,*args):
        selected=self.jobs.selection()
        data=self.api.workbench_status(selected[0]) if selected else {}
        self.cancel.configure(state="normal" if data.get("state")=="queued" else "disabled")
        text=summary(data) if selected else "选择任务查看检查结果。"
        if text!=self.report.get("1.0","end-1c"):
            self.report.configure(state="normal")
            self.report.delete("1.0","end")
            self.report.insert("1.0",text)
            self.report.configure(state="disabled")

    def draw(self):
        rows=self.api.workbench_status()["jobs"]
        ids={r["job_id"] for r in rows}
        for item in self.jobs.get_children():
            if item not in ids:
                self.jobs.delete(item)
        for job in rows:
            key=job["job_id"]
            values=(NAMES[job["kind"]],STATES[job["state"]],f"{job['elapsed_ms']/1000:.1f} s")
            if self.jobs.exists(key):
                self.jobs.item(key,values=values)
            else:
                self.jobs.insert("","end",iid=key,values=values)
        self.details()

    def refresh(self):
        self.draw()
        self.root.after(450,self.refresh)


if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from bcu_profile import read_service
    exe=Path(read_service()["command"]).with_name("pythonw.exe")
    if Path(sys.executable).parent!=exe.parent and exe.exists():
        subprocess.Popen([str(exe),"-I",str(Path(__file__).absolute())],creationflags=subprocess.CREATE_NO_WINDOW)
        sys.exit(0)
    from bcu import workbench
    from tkinter import messagebox
    try:
        load_config()
    except Exception:
        messagebox.showerror("BCU","请先检查本机 BCU 服务的注册配置。")
        raise SystemExit(1)
    root=tk.Tk()
    Board(root,workbench)
    root.mainloop()
