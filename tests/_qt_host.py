from contextlib import contextmanager
import json
import subprocess
import sys
import os
import secrets
from pathlib import Path
import time

@contextmanager
def sample():
    import win32gui, win32process
    initial = win32gui.GetForegroundWindow()
    token = secrets.token_hex(32)
    with subprocess.Popen([sys._base_executable, "-I", "-S", str(Path(__file__).with_name("_qt_sample.py"))],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW,
                          env={**os.environ, "BCU_TEST_TOKEN":token}) as p:
        try:
            info = json.loads(p.stdout.readline())
            assert p.pid == info["pid"] == win32process.GetWindowThreadProcessId(info["hwnd"])[1]
            assert initial and win32gui.GetForegroundWindow() == initial
            def status():
                time.sleep(.1)
                p.stdin.write(b"status\n")
                p.stdin.flush()
                return json.loads(p.stdout.readline())
            yield info, status, token
            assert win32gui.GetForegroundWindow() == initial
        finally:
            p.stdin.close()
            try:
                p.wait(timeout=4)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=3)
