"""Analyze a single text sample using an opt-in, disposable Microsoft VS Code host."""

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from threading import Lock

from ._appfiles import configured_path
from .isolated_windows import IsolatedHostError, run_vscode
from .policy import denied

_GATE = Lock()
_LANGUAGES = {"json": "vscode.json-language-features",
              "typescript": "vscode.bundled-typescript",
              "javascript": "vscode.bundled-typescript"}
_SEVERITIES = ("error", "warning", "information", "hint")
_FAILURES = {"LANGUAGE_UNAVAILABLE", "HOST_SCOPE_MISMATCH", "SAMPLE_NOT_SUPPORTED",
             "PROBE_FAILED", "DIAGNOSTICS_INCOMPLETE", "HOST_FAILED", "INVALID_RESULT"}
_MAX_BYTES = 65536


def _installation():
    exe = configured_path("BCU_VSCODE_EXE")
    if (exe.name.casefold() != "code.exe" or not exe.is_file() or exe.is_symlink()
            or (exe.parent / "data").exists()):
        raise IsolatedHostError("VSCODE_INSTALLATION_REQUIRED")
    # Accept the standard and versioned Windows layouts. This is a sanity check,
    # not a replacement for configuring a trusted local installation.
    candidates = [exe.parent / "resources" / "app" / "product.json"]
    candidates.extend(exe.parent.glob("*/resources/app/product.json"))
    for candidate in candidates:
        if candidate.is_file() and candidate.stat().st_size < (2 << 20):
            product = json.loads(candidate.read_bytes())
            if (product.get("nameLong") == "Visual Studio Code"
                    and product.get("applicationName") == "code"):
                return exe
    raise IsolatedHostError("VSCODE_INSTALLATION_REQUIRED")


def _validate(language, source):
    if not isinstance(language, str) or language not in _LANGUAGES:
        return "UNSUPPORTED_LANGUAGE"
    if not isinstance(source, str) or not source.strip() or "\x00" in source:
        return "INVALID_SAMPLE"
    try:
        if len(source) > _MAX_BYTES or len(source.encode("utf-8")) > _MAX_BYTES:
            return "SAMPLE_TOO_LARGE"
    except UnicodeError:
        return "INVALID_SAMPLE"
    if language == "json":
        # A JSON language server can open local schemas as well as download remote
        # ones. Reject selectors even in malformed documents and with escaped keys.
        decoded = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), source)
        if "$schema" in decoded.casefold():
            return "SCHEMA_REFERENCES_DISABLED"
    return None


def _prepare(root, language, source):
    runner = root / "runner"
    user = root / "profile" / "User"
    runner.mkdir()
    user.mkdir(parents=True)
    (root / "extensions").mkdir()
    (root / "request.json").write_text(json.dumps(
        {"language": language, "source": source}, ensure_ascii=False), encoding="utf-8")
    (runner / "package.json").write_text(json.dumps({
        "name": "bcu-isolated-diagnostics", "publisher": "better-computer-use",
        "version": "0.1.0", "engines": {"vscode": "^1.85.0"},
    }), encoding="utf-8")
    (user / "settings.json").write_text(json.dumps({
        "workbench.startupEditor": "none", "window.restoreWindows": "none",
        "workbench.enableExperiments": False, "extensions.autoCheckUpdates": False,
        "extensions.autoUpdate": False, "json.schemaDownload.enable": False,
        "typescript.disableAutomaticTypeAcquisition": True, "telemetry.telemetryLevel": "off",
    }), encoding="utf-8")
    script = Path(__file__).with_name("isolated_diagnostics.js")
    shutil.copyfile(script, runner / script.name)
    # Do not pass the MCP server's environment, credentials, Node options or profiles.
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "COMSPEC", "ProgramFiles",
                                       "ProgramFiles(x86)", "ProgramW6432", "OS", "PATHEXT",
                                       "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")
           if k in os.environ}
    for name in ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TMP", "TEMP"):
        env[name] = str(root)
    env["PATH"] = str(Path(env["SystemRoot"]) / "System32")
    return env


def _number(value, minimum=0, maximum=1_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("counter")
    return value


def _report(root, language, exit_code, checks):
    result = root / "result.json"
    if (not result.is_file() or result.is_symlink() or result.stat().st_size > 32768):
        return denied("NO_HOST_RESULT")
    data = json.loads(result.read_bytes())
    if data.get("ok") is not True or exit_code != 0:
        code = data.get("error")
        return denied(code if code in _FAILURES else "HOST_FAILED")
    version = data["version"]
    if not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", version) or data["language"] != language:
        return denied("INVALID_RESULT")
    counts = {key: _number(data["counts"][key]) for key in _SEVERITIES}
    total = sum(counts.values())
    if len(data["issues"]) != min(64, total):
        return denied("INVALID_RESULT")
    issues = []
    seen = dict.fromkeys(_SEVERITIES, 0)
    for item in data["issues"]:
        severity = item["severity"]
        if severity not in _SEVERITIES:
            return denied("INVALID_RESULT")
        seen[severity] += 1
        if seen[severity] > counts[severity]:
            return denied("INVALID_RESULT")
        code = item["code"]
        issues.append({
            "severity": severity, "line": _number(item["line"], 1, 65537),
            "column": _number(item["column"], 1, 65537),
            "code": _number(code, 0, 2**31 - 1) if code is not None else None,
        })
    return {"ok": True, "language": language, "engine": _LANGUAGES[language],
            "vscode_version": version, "counts": counts, "issues": issues,
            "truncated": total > len(issues), "coverage": "single_sample",
            "isolation": {"private_window_verified": True, "input_desktop_checks": checks,
                          "project_opened": False, "third_party_extensions": False,
                          "sample_executed": False}}


def vscode_diagnostics(language: str, source: str) -> dict:
    """Check a plain text sample only. Never execute it, supply paths, or open a user project."""
    invalid = _validate(language, source)
    if invalid:
        return denied(invalid)
    if not os.getenv("BCU_VSCODE_EXE"):
        return denied("VSCODE_NOT_CONFIGURED")
    if os.name != "nt":
        return denied("WINDOWS_REQUIRED")
    if not _GATE.acquire(blocking=False):
        return denied("HOST_BUSY")
    try:
        exe = _installation()
        with tempfile.TemporaryDirectory(prefix="bcu-diagnostics-") as temp:
            root = Path(temp)
            env = _prepare(root, language, source)
            exit_code, checks = run_vscode(exe, root, env)
            return _report(root, language, exit_code, checks)
    except IsolatedHostError as exc:
        return denied(str(exc))
    except Exception:
        # A failure can include absolute paths or sample text. Fail closed without logs.
        return denied("ISOLATED_DIAGNOSTICS_UNAVAILABLE")
    finally:
        _GATE.release()
