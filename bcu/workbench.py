"""Process-local workbench. Each fixed adapter owns one serial lane."""

from __future__ import annotations

import atexit
from copy import deepcopy
from dataclasses import dataclass, field
import os
from pathlib import PureWindowsPath
import secrets
import threading
import time

from ._appfiles import local_path
from .blender import inspect_library
from .isolated import _validate as validate_sample, vscode_diagnostics
from .policy import denied


KINDS = ("vscode.diagnostics", "blender.inspect")
_WAIT_LIMIT = 4
_TOTAL_LIMIT = 64
_QUEUE_SECONDS = 120
_KEEP_SECONDS = 300
_BLEND_GROUPS = ("scenes", "collections", "objects", "materials", "cameras")
_SEVERITIES = ("error", "warning", "information", "hint")
_KNOWN_ERRORS = frozenset({
    "BLENDER_FAILED", "BLENDER_TIMEOUT", "FILE_CHANGED", "FILE_OR_BLENDER_UNAVAILABLE",
    "UNSAFE_FILE", "NO_LIBRARY_RESULT", "HOST_BUSY", "HOST_TIMEOUT", "HOST_FAILED",
    "LANGUAGE_UNAVAILABLE", "DIAGNOSTICS_INCOMPLETE", "ISOLATION_NOT_VERIFIED",
    "INPUT_DESKTOP_CHANGED", "INTERACTIVE_SESSION_REQUIRED", "ISOLATED_DIAGNOSTICS_UNAVAILABLE",
    "VSCODE_INSTALLATION_REQUIRED", "VSCODE_NOT_CONFIGURED", "BLENDER_NOT_CONFIGURED",
    "WINDOWS_REQUIRED", "INVALID_RESULT", "NO_HOST_RESULT",
})


def _invalid(kind, params):
    if type(kind) is not str or kind not in KINDS:
        return "UNKNOWN_JOB_KIND"
    if type(params) is not dict:
        return "INVALID_JOB_PARAMETERS"
    if kind == "vscode.diagnostics":
        if set(params) != {"language", "source"}:
            return "INVALID_JOB_PARAMETERS"
        error = validate_sample(params["language"], params["source"])
        if error:
            return error
        if not os.getenv("BCU_VSCODE_EXE"):
            return "VSCODE_NOT_CONFIGURED"
    else:
        if set(params) != {"file"}:
            return "INVALID_JOB_PARAMETERS"
        value = params["file"]
        try:
            path = local_path(value)
            if (len(value) > 255 or path.name != value or PureWindowsPath(value).name != value
                    or path.suffix.lower() != ".blend"
                    or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in value)):
                return "EXPECTED_BLEND_FILENAME"
        except (ValueError, TypeError):
            return "EXPECTED_BLEND_FILENAME"
        if not os.getenv("BCU_BLENDER_EXE") or not os.getenv("BCU_BLENDER_ROOT"):
            return "BLENDER_NOT_CONFIGURED"
    return None


def _integer(value):
    if type(value) is not int or not 0 <= value <= 2**31 - 1:
        raise ValueError("INVALID_COUNTER")
    return value


def _run(kind, params):
    """Only allowlisted numeric data may leave an adapter, including on errors."""
    try:
        if kind == "vscode.diagnostics":
            result = vscode_diagnostics(params["language"], params["source"])
        elif kind == "blender.inspect":
            result = inspect_library(params["file"])
        else:
            return denied("UNKNOWN_JOB_KIND")
        if result.get("ok") is not True:
            error = result.get("error")
            return denied(error if error in _KNOWN_ERRORS else "ADAPTER_FAILED")
        if kind == "blender.inspect":
            counts = {k: _integer(result["library"][k]["count"]) for k in _BLEND_GROUPS}
            return {"ok": True, "counts": counts}
        counts = {k: _integer(result["counts"][k]) for k in _SEVERITIES}
        issues = []
        for item in result["issues"][:64]:
            severity = item["severity"]
            if severity not in _SEVERITIES:
                return denied("INVALID_RESULT")
            code = item.get("code")
            issues.append({"severity": severity, "line": _integer(item["line"]),
                           "column": _integer(item["column"]),
                           "code": _integer(code) if code is not None else None})
        return {"ok": True, "counts": counts, "issues": issues,
                "truncated": sum(counts.values()) > len(issues)}
    except Exception:
        # Provider exceptions can contain file names, source text or local paths.
        return denied("ADAPTER_FAILED")


@dataclass
class _Job:
    job_id: str
    kind: str
    submitted: float
    params: dict | None = field(repr=False)
    state: str = "queued"
    started: float | None = None
    finished: float | None = None
    result: dict | None = None

    def finish(self, state, now, result=None):
        self.state, self.finished, self.result = state, now, result
        self.params = None

    def public(self, now, detailed=False):
        end = now if self.finished is None else self.finished
        item = {"job_id": self.job_id, "kind": self.kind, "state": self.state,
                "elapsed_ms": max(0, int((end - self.submitted) * 1000))}
        if detailed and self.result is not None:
            item["result"] = deepcopy(self.result)
        return item


class _Workbench:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._changed = threading.Condition()
        self._jobs = {}
        self._threads = {}
        self._closed = False

    def _prune(self, now):
        for key, job in list(self._jobs.items()):
            if job.state == "queued" and now >= job.submitted + _QUEUE_SECONDS:
                job.finish("timed_out", job.submitted + _QUEUE_SECONDS, denied("QUEUE_TIMEOUT"))
            if job.finished is not None and now >= job.finished + _KEEP_SECONDS:
                del self._jobs[key]

    def submit(self, kind, params):
        if type(params) is dict:
            params = params.copy()
        error = _invalid(kind, params)
        if error:
            return denied(error)
        with self._changed:
            if self._closed:
                return denied("WORKBENCH_CLOSED")
            now = self._clock()
            self._prune(now)
            if sum(j.kind == kind and j.state == "queued" for j in self._jobs.values()) >= _WAIT_LIMIT:
                return denied("QUEUE_FULL")
            if len(self._jobs) >= _TOTAL_LIMIT:
                oldest = min((j for j in self._jobs.values() if j.finished is not None),
                             key=lambda j: j.finished, default=None)
                if not oldest:
                    return denied("QUEUE_FULL")
                del self._jobs[oldest.job_id]
            # Validated parameters are flat strings. Never keep the caller's mutable dict.
            job = _Job(secrets.token_hex(16), kind, now, params)
            self._jobs[job.job_id] = job
            if kind not in self._threads:
                thread = threading.Thread(target=self._lane, args=(kind,),
                                          name=f"bcu-{kind}", daemon=True)
                self._threads[kind] = thread
                try:
                    thread.start()
                except RuntimeError:
                    del self._threads[kind], self._jobs[job.job_id]
                    return denied("WORKER_START_FAILED")
            self._changed.notify_all()
            return {"ok": True, **job.public(now)}

    def _lane(self, kind):
        while True:
            with self._changed:
                now = self._clock()
                self._prune(now)
                records = [j for j in self._jobs.values() if j.kind == kind]
                if self._closed or not records:
                    self._threads.pop(kind, None)
                    return
                job = next((j for j in records if j.state == "queued"), None)
                if job is None:
                    expiry = min(j.finished + _KEEP_SECONDS for j in records)
                    self._changed.wait(max(0, expiry - now))
                    continue
                job.state, job.started = "running", now
                params, job.params = job.params, None
            # Never hold the shared lock while a bounded adapter is running.
            try:
                result = _run(kind, params)
            finally:
                params.clear()
            with self._changed:
                end = self._clock()
                state = "succeeded" if result["ok"] else "failed"
                if result.get("error") in ("HOST_TIMEOUT", "BLENDER_TIMEOUT"):
                    state = "timed_out"
                job.finish(state, end, result)
                self._changed.notify_all()
            del job, result, records

    def status(self, job_id=""):
        if type(job_id) is not str:
            return denied("UNKNOWN_JOB")
        with self._changed:
            now = self._clock()
            self._prune(now)
            if job_id:
                job = self._jobs.get(job_id)
                if not job:
                    return denied("UNKNOWN_JOB")
                return {"ok": True, **job.public(now, detailed=True)}
            return {"ok": True, "jobs": [j.public(now) for j in self._jobs.values()],
                    "kinds": list(KINDS), "queued_per_kind": _WAIT_LIMIT,
                    "queue_timeout_seconds": _QUEUE_SECONDS, "retention_seconds": _KEEP_SECONDS}

    def cancel(self, job_id):
        with self._changed:
            now = self._clock()
            self._prune(now)
            job = self._jobs.get(job_id) if type(job_id) is str else None
            if not job:
                return denied("UNKNOWN_JOB")
            if job.state != "queued":
                return {**denied("JOB_NOT_QUEUED"), "state": job.state}
            job.finish("cancelled", now)
            self._changed.notify_all()
            return {"ok": True, **job.public(now)}

    def close(self):
        with self._changed:
            self._closed = True
            for job in self._jobs.values():
                if job.state == "queued":
                    job.finish("cancelled", self._clock())
            threads = list(self._threads.values())
            self._changed.notify_all()
        # Let the host adapters enforce their 30/35 s limits and own process cleanup.
        for thread in threads:
            thread.join()
        with self._changed:
            self._jobs.clear()


_board = _Workbench()
atexit.register(_board.close)


def workbench_submit(kind: str, params: dict) -> dict:
    """Queue a fixed read-only adapter. No commands or project code are accepted."""
    return _board.submit(kind, params)


def workbench_status(job_id: str = "") -> dict:
    """List anonymous summaries, or request numeric results for one task."""
    return _board.status(job_id)


def workbench_cancel(job_id: str) -> dict:
    """Cancel queued work only. Running adapters retain ownership of their cleanup."""
    return _board.cancel(job_id)
