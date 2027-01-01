"""Explicit opt-in, offscreen Qt test process. No access to user content."""
import json
import os
import sys
import threading
from pathlib import Path
import ctypes as ct

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "build" / "qt-runtime"))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bcu.qt_provider import QtProvider
from PySide6.QtCore import QTimer, Qt, qVersion
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QLineEdit, QPushButton,
                             QCheckBox, QListWidget, QLabel)
app = QApplication([])
w = QWidget()
w.setObjectName("bcuRoot")
w.setWindowTitle("BCU synthetic Qt fixture")
w.setAttribute(Qt.WA_ShowWithoutActivating)
w.setWindowFlag(Qt.Tool, True)
box = QVBoxLayout(w)
edit = QLineEdit("sample")
check = QCheckBox("Test toggle")
button = QPushButton("Increment sample counter")
label = QLabel("0")
lst = QListWidget()
lst.addItems(["row"+str(i) for i in range(40)])
lst.setCurrentRow(0)
button.clicked.connect(lambda: label.setText(str(int(label.text())+1)))
for widget, name in [(edit, "bcuText"), (check,"bcuCheck"), (button,"bcuClick"), (label, "bcuResult"),(lst,"bcuList")]:
    widget.setObjectName(name)
    if hasattr(widget, "setAccessibleIdentifier"):
        widget.setAccessibleIdentifier(name)
    box.addWidget(widget)
w.setFixedSize(360,400)
w.move(ct.windll.user32.GetSystemMetrics(76)-1500,ct.windll.user32.GetSystemMetrics(77))
w.show()
bridge = QtProvider(w,os.environ.pop("BCU_TEST_TOKEN"),{
    "edit":(edit,["widget.append"]),
    "check":(check,["widget.check"]),
    "button":(button,["widget.invoke"],label),
    "list":(lst,["widget.select","widget.scroll"]),
})
ready = threading.Event()
finish = threading.Event()
def controller():
    while True:
        request = sys.stdin.buffer.readline()
        if request != b"status\n":
            finish.set()
            break
        ready.set()
def poll():
    if finish.is_set():
        app.quit()
    if ready.is_set():
        ready.clear()
        print(json.dumps(dict(text=edit.text(), checked=check.isChecked(), selected=lst.currentRow(),
                              count=int(label.text()), position=lst.verticalScrollBar().value())),flush=True)
threading.Thread(target=controller, daemon=True).start()
timer = QTimer()
timer.timeout.connect(poll)
timer.start(20)
QTimer.singleShot(90000,app.quit)
QTimer.singleShot(300,lambda: print(json.dumps(dict(pid=os.getpid(),hwnd=int(w.winId()),qt=qVersion())),flush=True))
sys.exit(app.exec())
