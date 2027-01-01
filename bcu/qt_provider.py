"""Optional app-side PySide6 integration. Explicit, named, nonsensitive controls only."""
import ctypes as ct
import hmac
import json
import os
import re
import secrets
import time

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import QCheckBox, QLineEdit, QPushButton, QListWidget, QLabel


class QtProvider:
    def __init__(self, window, token, widgets):
        if not re.fullmatch("[a-f0-9]{64}",token):
            raise ValueError("Expected a private app key")
        self.window = window
        self.hwnd = int(window.winId())
        self.token = token
        self.widgets = dict(widgets)
        self.pending = {}
        self.server = QLocalServer(window)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self._accept)
        if not self.server.listen(f"bcu-widget-{os.getpid()}-{self.hwnd}"):
            raise RuntimeError("Cannot bind provider")

    def _accept(self):
        conn = self.server.nextPendingConnection()
        conn.disconnected.connect(conn.deleteLater)
        conn.setReadBufferSize(4096)
        QTimer.singleShot(3000, conn, conn.abort)
        def receive():
            if not conn.canReadLine():
                return
            try:
                packet = json.loads(bytes(conn.readLine(4096)))
                reply = self._handle(packet)
            except Exception:
                reply = {"ok":False}
            conn.write(json.dumps(reply).encode("ascii")+b"\n")
            conn.flush()
            conn.disconnectFromServer()
        conn.readyRead.connect(receive)
        receive()

    def _handle(self,r):
        if not hmac.compare_digest(r["token"],self.token):
            raise ValueError
        def check():
            current = ct.windll.user32.GetForegroundWindow()
            if (not current or current == self.hwnd or current != r["foreground"]
                    or self.window.isActiveWindow() or self.window.isMinimized()
                    or not self.window.isVisible() or int(self.window.winId()) != self.hwnd):
                raise ValueError
        check()
        p = r["params"]
        action = r["action"]
        widget, allowed, *extra = self.widgets[p["widget"]]
        if (action not in allowed or widget.window() != self.window
                or not widget.isVisible() or not widget.isEnabled()):
            raise ValueError
        if action == "widget.append" and type(widget) is QLineEdit:
            if (widget.isReadOnly() or widget.echoMode()!=QLineEdit.Normal or widget.hasSelectedText()
                    or widget.inputMask() or widget.validator() or widget.completer()):
                raise ValueError
            before = widget.text()
            wanted = before+p["text"]
            if (not 1 <= len(p["text"]) <= 512 or not p["text"].isprintable()
                    or len(wanted.encode("utf-16-le"))//2 > widget.maxLength()
                    or widget.cursorPosition() != len(before.encode("utf-16-le"))//2):
                raise ValueError
            read = widget.text
            act = lambda: widget.insert(p["text"])
        elif action == "widget.check" and type(widget) is QCheckBox and not widget.isTristate():
            wanted = p["checked"]
            if type(wanted) is not bool: raise ValueError
            read = widget.isChecked
            act = lambda: widget.setChecked(wanted)
        elif action == "widget.invoke" and type(widget) is QPushButton:
            counter = extra[0]
            if type(counter) is not QLabel or counter.window() != self.window:
                raise ValueError
            read = lambda: int(counter.text())
            wanted = read() + 1
            act = widget.click
        elif action == "widget.select" and type(widget) is QListWidget:
            wanted = p["index"]
            if type(wanted) is not int or not 0 <= wanted < min(1000,widget.count()):
                raise ValueError
            read = widget.currentRow
            act = lambda: widget.setCurrentRow(wanted)
        elif action == "widget.scroll" and type(widget) is QListWidget:
            bar = widget.verticalScrollBar()
            read = bar.value
            if type(p["lines"]) is not int or not 1 <= abs(p["lines"]) <= 10: raise ValueError
            wanted = min(bar.maximum(),max(bar.minimum(),read()+p["lines"]))
            act = lambda: bar.setValue(wanted)
        else:
            raise ValueError
        state = (action,p,read(),wanted,id(widget))
        now = time.monotonic()
        if not r["plan"]:
            key = secrets.token_hex(16)
            self.pending = {key: (state,now+30)}
            QTimer.singleShot(30000,self.window,lambda:self.pending.pop(key,None))
            return {"ok": True,"plan":key}
        old,expiry = self.pending.pop(r["plan"])
        if now >= expiry or old != state:
            raise ValueError
        check()
        if read() != wanted: act()
        check()
        return {"ok":True, "verified":read()==wanted}
