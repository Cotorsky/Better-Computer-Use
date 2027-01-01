"""Review reachable Git history and the index locally. Never print matching data."""
from __future__ import annotations

import collections
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = {".venv","workspace","dist","build","bcu-rules","backups",".codex","node_modules",
           "site-packages","__pycache__"}
DENY_EXT = {".exe",".dll",".db",".sqlite",".7z",".whl",".xlsx",".zip",".env",".vsix",
            ".pem",".pfx",".key",".p12",".log",".dmp",".pyc",".blend",".psd",".jpg",".png",".webp"}
RULES = {
    "user_dir": re.compile(rb"(?i)(?:[a-z]:[\\/]+(?:users|documents and settings)[\\/]+|/(?:home|Users)/)(?!public\b|example\b|user\b|test\b|demo\b|<|%|\$)[\w.\x80-\xff-]+"),
    "private_key": re.compile(rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    "service_token": re.compile(rb"\b(?:gh[pours]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{24,}|AKIA[A-Z0-9]{16}|xox[baprs]-[A-Za-z0-9-]{12,})"),
    "embedded_auth": re.compile(rb"(?i)https?://[^/@\s:]+:[^/@\s]+@"),
    "authorization": re.compile(rb"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9_./+~-]{24,}"),
    "credential_literal": re.compile(rb"""(?i)["']?(?:password|passwd|access_token|api[_-]?key|client_secret)["']?\s*[:=]\s*["'][a-z0-9/+_=-]{15,}["']"""),
    "mail": re.compile(rb"(?i)[A-Za-z0-9._+-]+@(?!users\.noreply\.github\.com\b|example\.(?:com|org|net)\b)[\w.-]+\.[a-z]{2,}\b"),
    "private_ip": re.compile(rb"(?<![.\d])(?:192\.168|10\.[0-9]{1,3}|172\.(?:1[6-9]|2[0-9]|3[01]))\.[0-9]{1,3}\.[0-9]{1,3}(?![.\d])"),
}


def git(*args):
    return subprocess.check_output(["git",*args],cwd=ROOT,stderr=subprocess.PIPE)


def path_flags(name):
    p=PurePosixPath(name.casefold())
    if (set(p.parts)&PRIVATE or p.suffix in DENY_EXT or p.name in
            (".env","config.toml",".mcp.json","credentials","auth.json","status.json","policy.json") or
            ".local." in p.name or ".private." in p.name or "local" in p.parts or
            p.name.startswith((".env.","local-inventory-","local-window-"))):
        return ["private_path"]
    return []


def content_flags(raw):
    if b"\0" in raw:
        return ["binary_review"]
    return [label for label,pattern in RULES.items() if pattern.search(raw)]


def report():
    paths=collections.defaultdict(set)
    commits=git("rev-list","--all").decode("ascii").splitlines()
    flags=[]
    # Inspect every filename, including a file re-used under another path.
    trees=[git("ls-files","-s","-z")]+[git("ls-tree","-rz",sha) for sha in commits]
    for tree in trees:
        for item in tree.split(b"\0"):
            if not item:
                continue
            entry,filename=item.split(b"\t",1)
            name=filename.decode("utf-8","replace")
            mode,kind,sha=entry.split(b" ")
            if mode not in (b"100644",b"100755"):
                flags.append(("unreviewed_type",name))
            paths[(sha if kind==b"blob" else kind).decode("ascii")].add(name)
    for oid,names in paths.items():
        for name in names:
            flags.extend((reason,name) for reason in path_flags(name))
        for reason in content_flags(git("cat-file","blob",oid)):
            flags.append((reason,sorted(names)[0]+"@"+oid[:9]))
    for sha in commits:
        message=git("show","-s","--format=%ae%n%ce%n%B",sha)
        flags.extend((reason,"commit "+sha[:9]) for reason in content_flags(message))
    tags=git("for-each-ref","--format=%(taggeremail)%0a%(contents)","refs/tags")
    flags.extend((reason,"tag") for reason in content_flags(tags))
    return {"commits":len(commits),"blobs_including_index":len(paths),
            "findings":sorted(set(flags))}


if __name__=="__main__":
    result=report()
    print(json.dumps(result,ensure_ascii=True))
    sys.exit(bool(result["findings"]))
