"""Background reveal for conventional report-mode SysListView32 controls."""
import ctypes as ct
import time
from . import scroll
from .policy import denied

ACTIONS = {"report.reveal"}
_Stop = scroll._Stop
_COUNT, _NEXT, _REVEAL, _TOP, _PAGE, _EDIT = (0x1004,0x100C,0x1013,0x1027,0x1028,0x1018)
_SELECTED = 2


def valid(action, params):
    return (action=="report.reveal" and type(params) is dict and set(params)=={"child_hwnd","index"}
            and type(params["child_hwnd"]) is int and 0 < params["child_hwnd"] < 0xffffffff
            and type(params["index"]) is int and 0 <= params["index"] < 1000000)


class _Report(scroll._Desktop):
    @staticmethod
    def validate_control(name,real,style):
        if (name!="SysListView32" or real!=name or not style & 0x40000000
                or style & 3 != 1 or style & (0x0400|0x1000|0x2000)):
            raise _Stop("EXPECTED_NATIVE_REPORT")

    def ask(self,child,msg,index=0,flags=0):
        if msg not in (_COUNT,_TOP,_PAGE,_EDIT,_NEXT,_REVEAL):
            raise _Stop("INVALID_REPORT_QUERY")
        if msg==_REVEAL and not self.write_attempted:
            raise _Stop("UNPLANNED_REVEAL")
        value=ct.c_size_t()
        if not self._send(child,msg,index,flags,scroll._FLAGS,250,ct.byref(value)):
            raise _Stop("REPORT_TIMEOUT_OR_BLOCKED")
        return ct.c_ssize_t(value.value).value

    def state(self,child,index):
        if self.ask(child,_EDIT):
            raise _Stop("LABEL_EDIT_ACTIVE")
        count=self.ask(child,_COUNT)
        top=self.ask(child,_TOP)
        page=self.ask(child,_PAGE)
        if not 0 <= index < count <= 1000000 or not 0 <= top < count or not 0 < page <= 100000:
            raise _Stop("INVALID_REPORT_RANGE")
        selection=[]
        while True:
            position=self.ask(child,_NEXT,selection[-1] if selection else -1,_SELECTED)
            if position==-1:
                break
            if not 0<=position<count or len(selection)>=32 or (selection and position<=selection[-1]):
                raise _Stop("REPORT_SELECTION_UNSTABLE")
            selection.append(position)
        return (count,top,page,selection)


def _transaction(d,window,child,index,guard):
    target=d.fingerprint(window.hwnd,window.pid,child)
    if window.executable.casefold() in {"explorer.exe","consent.exe","credentialuibroker.exe","logonui.exe"}:
        raise _Stop("USE_APP_SPECIFIC_ROUTE")
    birth=scroll._process_birth(window.pid)
    with d.watch(window.pid,child) as check:
        def confirm():
            check()
            d.background_only(window.pid)
            if (d.fingerprint(window.hwnd,window.pid,child)!=target or
                    scroll._process_birth(window.pid)!=birth):
                raise _Stop("REPORT_TARGET_CHANGED")
        confirm()
        state=d.state(child,index)
        total,first,page,selected=state
        signature=(target,birth,index,state)
        visible=first<=index<first+page
        result=dict(ok=True,index=index,count=total,first_line=first,page=page,
                    selected_count=len(selected),already_visible=visible)
        confirm()
        if guard is None:
            return {**result,"guard":signature,"mode":"preview"}
        if signature!=guard or d.state(child,index)!=state:
            raise _Stop("REPORT_PREVIEW_STALE")
        confirm()
        if not visible:
            d.write_attempted=True
            if not d.ask(child,_REVEAL,index,0):
                raise _Stop("REPORT_REVEAL_FAILED")
            time.sleep(.08)
        confirm()
        n,top,rows,selection=d.state(child,index)
        confirm()
        if (total,page,selected)!=(n,rows,selection) or not top<=index<top+rows:
            raise _Stop("REPORT_READBACK_FAILED")
        return {**result,"mode":"apply","verified":True,"after_first_line":top,
                "selection_preserved":True,"changed":top!=first}


def reveal(window,params,guard=None):
    if not valid("report.reveal",params):
        return denied("INVALID_REPORT_ARGUMENTS")
    d=_Report()
    try:
        result=_transaction(d,window,params["child_hwnd"],params["index"],guard)
    except Exception as exc:
        result={**denied(str(exc) if isinstance(exc,_Stop) else "REPORT_UNAVAILABLE"),
                "outcome_unknown":d.write_attempted}
    return {**result,**scroll._event_report(d),"write_attempted":d.write_attempted,"foreground_changes_seen":d.foreground_changes,
            "focus_changes_seen":d.focus_changes}
