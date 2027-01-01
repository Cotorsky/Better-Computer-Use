"""Native, scalar-only queries. Tree handles stay within one short-lived worker."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
from pathlib import PureWindowsPath

from .control_native import NativeControls
from .owner_rules import candidates
from .scroll import _FLAGS, _Stop, _bind
from .text import _safe_target

_LB_COUNT, _LB_SEL, _LB_SET_SEL, _LB_HEIGHT, _LB_TOP, _LB_SET_TOP = (
    0x18B, 0x188, 0x186, 0x1A1, 0x18E, 0x197)
_LV_COUNT, _LV_NEXT, _LV_ENSURE, _LV_TOP, _LV_PAGE, _LV_EDIT, _LV_GROUP, _LV_SELECTED = (
    0x1004, 0x100C, 0x1013, 0x1027, 0x1028, 0x1018, 0x10AF, 0x1032)
_TV_EXPAND, _TV_COUNT, _TV_NEXT, _TV_EDIT, _TV_STATE, _TV_EXT = (
    0x1102, 0x1105, 0x110A, 0x110F, 0x1127, 0x112D)
_ROOT, _NEXT, _PARENT, _CHILD, _DROPHILITE, _CARET = 0, 1, 3, 4, 8, 9
_EXPANDED, _WARMED, _PARTIAL = 0x20, 0x40, 0x80
_STATE_MASK = _EXPANDED | _WARMED | _PARTIAL
_EMPTY = {
    "ListBox": {_LB_COUNT, _LB_SEL, _LB_HEIGHT, _LB_TOP},
    "SysListView32": {_LV_COUNT, _LV_TOP, _LV_PAGE, _LV_EDIT, _LV_GROUP, _LV_SELECTED},
    "SysTreeView32": {_TV_COUNT, _TV_EDIT, _TV_EXT},
}


def _same_machine(pid):
    # A tree item is an opaque native-width handle. Reject mismatched bitness
    # instead of truncating, guessing its representation, or opening remote memory.
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    process = _bind(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)(0x1000, 0, pid)
    if not process:
        raise _Stop("TARGET_UNAVAILABLE")
    try:
        wow = _bind(kernel, "IsWow64Process2", wt.BOOL, wt.HANDLE, ct.c_void_p, ct.c_void_p)

        def machine(handle):
            guest, host = wt.WORD(), wt.WORD()
            if not wow(handle, ct.byref(guest), ct.byref(host)):
                raise _Stop("TREE_MACHINE_UNKNOWN")
            if not (guest.value or host.value):
                raise _Stop("TREE_MACHINE_UNKNOWN")
            return guest.value or host.value
        own = _bind(kernel, "GetCurrentProcess", wt.HANDLE)()
        if machine(process) != machine(own):
            raise _Stop("TREE_MACHINE_MISMATCH")
    finally:
        _bind(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)(process)


class OwnerControls(NativeControls):
    @staticmethod
    def validate_control(name, real, style):
        if not candidates(name, real, style):
            raise _Stop("UNSUPPORTED_OWNER_CONTROL")

    def identify(self, hwnd, pid, child):
        root = self.root(hwnd, pid)
        info = self.fingerprint(hwnd, pid, child)
        chain = info["chain"]
        kind = info["class_name"]
        if (len(chain) != 2 or chain[0][1] != root["thread"] or chain[0][2] != kind
                or self._unique(hwnd, chain[0][3]) != child):
            raise _Stop("OWNER_CONTROL_MISMATCH")
        image = PureWindowsPath(root["image"]).name
        _safe_target(image, info)
        if image.casefold() == "explorer.exe" or root["window_class"].startswith("Chrome_WidgetWin_"):
            raise _Stop("USE_APP_SPECIFIC_ROUTE")
        affinity = wt.DWORD()
        if (not _bind(self.user, "GetWindowDisplayAffinity", wt.BOOL, wt.HWND,
                      ct.POINTER(wt.DWORD))(hwnd, ct.byref(affinity)) or affinity.value):
            raise _Stop("PROTECTED_OR_UNKNOWN_WINDOW")
        if kind == "SysTreeView32":
            _same_machine(pid)
        return root, info


class State:
    """Only a verified, authorized control may be queried by this object."""

    def __init__(self, desktop, child, kind, check):
        self.d = desktop
        self.child = child
        self.kind = kind
        self.check = check
        self.nodes = set()
        self.action = None

    def _allowed(self, msg, w, l):
        if msg in _EMPTY.get(self.kind, ()):
            return w == l == 0
        if self.kind == "SysListView32" and msg == _LV_NEXT:
            return -1 <= w < 1_000_000 and l in (1, 2)
        if self.kind == "SysTreeView32":
            if msg == _TV_NEXT:
                return ((w in (_ROOT, _CARET, _DROPHILITE) and l == 0) or
                        (w in (_CHILD, _NEXT, _PARENT) and l in self.nodes))
            if msg == _TV_STATE:
                return w in self.nodes and l == _STATE_MASK
        if not self.d.write_attempted:
            return False
        if self.kind == "ListBox":
            return ((self.action == "owner.scroll" and msg == _LB_SET_TOP
                     and l == 0 and 0 <= w < 1_000_000)
                    or (self.action == "owner.select" and msg == _LB_SET_SEL
                        and l == 0 and 0 <= w <= 65534))
        if self.kind == "SysListView32":
            return self.action == "owner.reveal" and msg == _LV_ENSURE and l == 0 and 0 <= w <= 65534
        return (self.kind == "SysTreeView32" and msg == _TV_EXPAND and l in self.nodes
                and (self.action, w) in (("owner.expand", 2), ("owner.collapse", 1)))

    def ask(self, msg, w=0, l=0):
        if not self._allowed(msg, w, l):
            raise _Stop("INVALID_OWNER_QUERY")
        result = ct.c_size_t()
        if not self.d._send(self.child, msg, w, l, _FLAGS, 150, ct.byref(result)):
            raise _Stop("OWNER_TIMEOUT_OR_DENIED")
        if msg == _TV_NEXT:
            # No dereference, conversion to an address, or caller input. Only an
            # observed handle on this control can be reused for the next operation.
            value = result.value
            if value >= 1 << (ct.sizeof(ct.c_void_p) * 8 - 1):
                raise _Stop("INVALID_TREE_ITEM")
            if value:
                self.nodes.add(value)
            return value
        return ct.c_int32(result.value).value

    def _list(self, action, params):
        if action == "owner.scroll":
            top, count, maximum = self.d.position(self.child, self.kind)
        else:
            # A compact list can have no scrollbar at all and still be selectable.
            count, top = self.ask(_LB_COUNT), self.ask(_LB_TOP)
            maximum = count - 1
        height, selected = self.ask(_LB_HEIGHT), self.ask(_LB_SEL)
        if (not 0 < height <= 8192 or not -1 <= selected < count
                or not 0 <= top < count <= 1_000_000):
            raise _Stop("OWNER_LIST_UNSTABLE")
        if action == "owner.select" and params["index"] >= count:
            raise _Stop("OWNER_INDEX_OUT_OF_RANGE")
        return dict(top=top, count=count, maximum=maximum, height=height, selected=selected)

    def _report(self, params):
        if self.ask(_LV_EDIT) or self.ask(_LV_GROUP):
            raise _Stop("OWNER_REPORT_EDIT_OR_GROUP")
        count, top, page = self.ask(_LV_COUNT), self.ask(_LV_TOP), self.ask(_LV_PAGE)
        if not 0 <= params["index"] < count <= 1_000_000 or not 0 <= top < count or not 0 < page <= 100000:
            raise _Stop("OWNER_INDEX_OUT_OF_RANGE")
        focused = self.ask(_LV_NEXT, -1, 1)
        selected_count = self.ask(_LV_SELECTED)
        if not -1 <= focused < count or not 0 <= selected_count <= 32:
            raise _Stop("OWNER_REPORT_UNSTABLE")
        selected = []
        for _ in range(selected_count):
            prev = selected[-1] if selected else -1
            item = self.ask(_LV_NEXT, prev, 2)
            if not prev < item < count:
                raise _Stop("OWNER_REPORT_UNSTABLE")
            selected.append(item)
        if self.ask(_LV_NEXT, selected[-1] if selected else -1, 2) != -1:
            raise _Stop("OWNER_REPORT_UNSTABLE")
        return dict(count=count, top=top, page=page, selected=selected, focused=focused)

    def _branch(self, path):
        self.nodes.clear()
        # No edit session, drop target, multiselect or state-image checkboxes.
        if self.ask(_TV_EDIT) or self.ask(_TV_EXT) & 0x382 or self.ask(_TV_NEXT, _DROPHILITE):
            raise _Stop("UNSUPPORTED_TREE_MODE")
        count = self.ask(_TV_COUNT)
        if not 1 <= count <= 1_000_000:
            raise _Stop("INVALID_TREE_SIZE")
        node, chain = 0, []
        for depth, ordinal in enumerate(path):
            parent = node
            node = self.ask(_TV_NEXT, _CHILD if depth else _ROOT, parent)
            for _ in range(ordinal):
                if not node or node in chain:
                    raise _Stop("TREE_PATH_UNAVAILABLE")
                chain.append(node)
                node = self.ask(_TV_NEXT, _NEXT, node)
            if not node or node in chain or self.ask(_TV_NEXT, _PARENT, node) != parent:
                raise _Stop("TREE_PATH_UNAVAILABLE")
            chain.append(node)
            state = self.ask(_TV_STATE, node, _STATE_MASK) & _STATE_MASK
            if state not in (_WARMED, _WARMED | _EXPANDED):
                # First expansion can execute parent callbacks or lazy-load data.
                raise _Stop("TREE_BRANCH_NOT_WARMED")
            if depth < len(path) - 1 and not state & _EXPANDED:
                raise _Stop("TREE_ANCESTOR_COLLAPSED")
            self.check()
        first_child = self.ask(_TV_NEXT, _CHILD, node)
        if not first_child or self.ask(_TV_NEXT, _PARENT, first_child) != node:
            raise _Stop("TREE_BRANCH_HAS_NO_STATIC_CHILD")
        selection = self.ask(_TV_NEXT, _CARET)
        if selection and selection != node:
            # Collapsing a selected descendant would change the effective selection.
            item = selection
            for _ in range(16):
                item = self.ask(_TV_NEXT, _PARENT, item)
                if not item:
                    break
                if item == node:
                    raise _Stop("TREE_SELECTED_DESCENDANT")
            else:
                raise _Stop("TREE_SELECTION_UNCERTAIN")
        return dict(count=count, chain=chain, first_child=first_child, selected=selection,
                    expanded=bool(state & _EXPANDED))

    def read(self, action, params):
        if self.kind == "ListBox":
            return self._list(action, params)
        if self.kind == "SysListView32":
            return self._report(params)
        return self._branch(params["path"])

    def change(self, action, state, requested):
        if self.d.write_attempted:
            raise _Stop("OWNER_ALREADY_ATTEMPTED")
        if action == "owner.select":
            self.d.expected_list_item = (self.child, requested + 1)
        self.action = action
        # Custom rendering can call back into application code. Treat an
        # unanticipated activation after a write as an unknown outcome.
        self.d.strict_after_invoke = True
        self.d.write_attempted = True
        if action == "owner.scroll":
            accepted = self.ask(_LB_SET_TOP, requested) == 0
        elif action == "owner.select":
            accepted = self.ask(_LB_SET_SEL, requested) == requested
        elif action == "owner.reveal":
            accepted = self.ask(_LV_ENSURE, requested, 0) == 1
        else:
            accepted = self.ask(_TV_EXPAND, 2 if requested else 1, state["chain"][-1]) != 0
        if not accepted:
            raise _Stop("OWNER_CONTROL_DECLINED")
