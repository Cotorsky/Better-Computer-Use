"""Exact, offline policy for renamed Electron apps with a verified app.asar."""
from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import struct

from ._appfiles import configured_path, read_json_bytes
from .electron_native import _check_file, _local, _unique, _EXE_HASH
from .scroll import _Stop


CHROMIUM_ACTIONS = frozenset({"chromium.append", "chromium.scroll", "chromium.expand", "chromium.select"})
_SELECTION_ARCHIVE = "f9dcd1fe90f822e66841115e6054d8ae87b9c680c29e52c074a5ef39b93f94ab"
_OPTION_IDS = frozenset({"intro", "part-one", "part-two"})
_RULE_KEYS = {"rule", "action", "executable", "exe_sha256", "archive", "archive_sha256",
              "window_class", "entry", "role", "automation_id", "selector"}
_DISCLOSURE = {"parent_id", "panel_id", "caption"}
_CAPTIONS = frozenset({
    "Details", "More details", "Extra details", "Show details", "Information",
    "详情", "展开详情", "更多详情", "详细信息", "说明", "更多信息",
})
_BROWSERS = {
    "chrome.exe", "chrome_proxy.exe", "msedge.exe", "msedgewebview2.exe", "msedge_proxy.exe",
    "chromium.exe", "brave.exe", "browser.exe", "opera.exe", "vivaldi.exe", "firefox.exe",
    "iexplore.exe", "cefclient.exe", "webviewhost.exe", "electron.exe",
}
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,95}")
_ALIAS = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,47}")
_VERSION = r"(?:app-)?v?[0-9]+(?:\.[0-9]+){1,5}(?:[-_][A-Za-z0-9.]+)?"
_ARCHIVE = re.compile(r"(?:(?:versions?/)?"+_VERSION+r"/)?resources/app\.asar", re.I)
_DIGEST = re.compile("[0-9a-f]{64}")
_ENTRY = re.compile(r"(?:[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}/){0,16}[A-Za-z0-9_-][A-Za-z0-9_.-]{0,127}\.html?")
# The published Electron packaging sentinel. No fuse value is read or modified.
_ELECTRON = b"dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX"


def browser_name(name):
    return name.casefold() in _BROWSERS


def valid(action, params):
    if type(action) is not str or action not in CHROMIUM_ACTIONS or type(params) is not dict:
        return False
    if action == "chromium.select":
        return (set(params) == {"rule"} and type(params["rule"]) is str
                and bool(_ALIAS.fullmatch(params["rule"])))
    field = {"chromium.append": "text", "chromium.scroll": "lines",
             "chromium.expand": "expanded"}[action]
    if (set(params) != {"rule", field} or type(params["rule"]) is not str
            or not _ALIAS.fullmatch(params["rule"])):
        return False
    v = params[field]
    if field == "expanded":
        return type(v) is bool
    if field == "lines":
        return type(v) is int and v in (-1, 1)
    return type(v) is str and 1 <= len(v) <= 128 and v.isprintable() and bool(v.strip())


def parse_rules(raw):
    doc = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    if (type(doc) is not dict or set(doc) != {"version", "rules"} or type(doc["version"]) is not int
            or doc["version"] != 1 or type(doc["rules"]) is not list or len(doc["rules"]) > 64):
        raise ValueError
    seen, table = set(), {}
    for rule in doc["rules"]:
        if type(rule) is not dict or any(type(v) is not str for v in rule.values()):
            raise ValueError
        action = rule.get("action")
        extras = {"chromium.expand": _DISCLOSURE, "chromium.select": {"parent_id", "from_id"}}
        fields = _RULE_KEYS | extras.get(action, set())
        if (action not in CHROMIUM_ACTIONS or set(rule) != fields
                or not _ALIAS.fullmatch(rule["rule"]) or rule["rule"] in table
                or rule["window_class"] != "Chrome_WidgetWin_1"
                or not _ARCHIVE.fullmatch(rule["archive"]) or not _ENTRY.fullmatch(rule["entry"])
                or not all(_DIGEST.fullmatch(rule[k]) for k in ("exe_sha256", "archive_sha256", "selector"))):
            raise ValueError
        exe = _local(rule["executable"])
        if exe.suffix.casefold() != ".exe" or browser_name(exe.name):
            raise ValueError
        uid = rule["automation_id"]
        if not _NAME.fullmatch(uid) and not (action == "chromium.scroll" and uid == ""):
            raise ValueError
        if action == "chromium.select":
            # A generic SelectionItem operation can submit a form or run application
            # callbacks. Only the reviewed, immutable display-only app is eligible.
            if (rule["exe_sha256"] != _EXE_HASH or rule["archive_sha256"] != _SELECTION_ARCHIVE
                    or rule["entry"] != "index.html" or rule["role"] != "ListItem"
                    or rule["archive"] != "resources/app.asar" or rule["parent_id"] != "section-list"
                    or uid not in _OPTION_IDS or rule["from_id"] not in _OPTION_IDS
                    or uid == rule["from_id"]):
                raise ValueError
        elif action == "chromium.expand":
            if (rule["role"] != "Button" or rule["caption"] not in _CAPTIONS
                    or not all(_NAME.fullmatch(rule[k]) for k in ("parent_id", "panel_id"))
                    or len({uid, rule["parent_id"], rule["panel_id"]}) != 3):
                raise ValueError
        elif action == "chromium.append":
            if rule["role"] != "Edit":
                raise ValueError
        elif rule["role"] not in ("Group", "Pane", "List", "Document"):
            raise ValueError
        key = (exe, rule["archive"].casefold(), rule["entry"].casefold(), uid or rule["selector"])
        if key in seen:
            raise ValueError
        seen.add(key)
        table[rule["rule"]] = rule
    return table, hashlib.sha256(raw).hexdigest()


def rules():
    if not os.getenv("BCU_CHROMIUM_RULES"):
        return {}, ""
    try:
        return parse_rules(read_json_bytes(configured_path("BCU_CHROMIUM_RULES"), 131072))
    except (OSError, ValueError, TypeError, RecursionError):
        raise _Stop("INVALID_CHROMIUM_RULES") from None


class _HTML(HTMLParser):
    """Classify declared form fields and strictly declarative details sections."""
    def __init__(self):
        super().__init__()
        self.nodes = {}
        self.stack = []
        self.active = False
        self.csp = False

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if (tag in {"script", "iframe", "object", "embed", "webview", "frame", "base", "form", "svg",
                    "a", "area", "link", "template", "portal", "math"}
                or any(k.startswith("on") for k in attrs) or len(attrs) != len(attributes)
                or str(attrs.get("http-equiv")).lower() == "refresh"):
            self.active = True
        if tag == "meta" and str(attrs.get("http-equiv")).lower() == "content-security-policy":
            tokens = {part.strip().lower() for part in str(attrs.get("content")).split(";")}
            self.csp |= ("default-src 'none'" in tokens and "form-action 'none'" in tokens
                         and not any(t.startswith("script-src") for t in tokens))
        node = {"tag": tag, "attrs": attrs, "parent": self.stack[-1] if self.stack else None,
                "children": [], "text": []}
        if self.stack:
            self.stack[-1]["children"].append(node)
        if "id" in attrs:
            self.nodes.setdefault(attrs["id"], []).append(node)
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
                       "param", "source", "track", "wbr"}:
            self.stack.append(node)

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1]["tag"] == tag:
            self.stack.pop()
        else:
            self.active = True

    def handle_data(self, text):
        if self.stack:
            self.stack[-1]["text"].append(text)

    def one(self, key):
        nodes = self.nodes.get(key, [])
        if len(nodes) != 1:
            raise _Stop("STATIC_ID_MISSING_OR_AMBIGUOUS")
        return nodes[0]


def check_html(rule, raw):
    if rule["action"] == "chromium.scroll":
        # ScrollPattern validates the actual visible control and exact UIA ancestry.
        return
    markup = _HTML()
    markup.feed(raw.decode("utf-8-sig"))
    markup.close()
    target = markup.one(rule["automation_id"])
    attrs = target["attrs"]
    if rule["action"] == "chromium.select":
        parent = markup.one(rule["parent_id"])
        if (target["tag"] != "span" or attrs.get("role") != "option" or target["parent"] is not parent
                or parent["attrs"].get("role") != "listbox"
                or markup.one(rule["from_id"])["parent"] is not parent):
            raise _Stop("UNSAFE_SELECTION")
        return
    if rule["action"] == "chromium.append":
        if (target["tag"] != "input" or attrs.get("type", "text") != "text"
                or attrs.get("role", "textbox") != "textbox" or attrs.get("autocomplete") not in (None, "off")
                or any(k.startswith("on") for k in attrs)
                or set(attrs) & {"readonly", "hidden", "disabled", "contenteditable", "form", "list"}):
            raise _Stop("UNSAFE_INPUT")
        return
    parent = markup.one(rule["parent_id"])
    panel = markup.one(rule["panel_id"])
    box = parent["parent"]
    if (markup.active or not markup.csp or markup.stack or target["tag"] != "span"
            or attrs != {"id": rule["automation_id"], "role": "button", "aria-controls": rule["panel_id"]}
            or target["children"] or "".join(target["text"]).strip() != rule["caption"]
            or target["parent"] is not parent or parent["tag"] != "summary"
            or parent["attrs"] != {"id": rule["parent_id"]} or len(parent["children"]) != 1
            or "".join(parent["text"]).strip() or not box or box["tag"] != "details"
            or set(box["attrs"]) - {"open", "id"} or len(box["children"]) != 2
            or box["children"][0] is not parent or box["children"][1] is not panel
            or panel["tag"] not in ("div", "section") or panel["attrs"].get("role") != "region"
            or set(panel["attrs"]) - {"id", "role", "aria-label"}
            or panel["children"] or not "".join(panel["text"]).strip()):
        raise _Stop("DECLARATIVE_DETAILS_REQUIRED")


def _hash(stream, want_marker=False):
    """Check file identity without loading executable code or inspecting a process."""
    digest = hashlib.sha256()
    tail = b""
    detected = not want_marker
    for block in iter(lambda: stream.read(1024*1024), b""):
        digest.update(block)
        if not detected:
            detected = _ELECTRON in tail + block
            tail = block[-len(_ELECTRON):]
    if not detected:
        raise _Stop("ELECTRON_IDENTITY_UNVERIFIED")
    return digest.hexdigest()


def _entry(stream, files, offset, size, name, maximum):
    node = {"files": files}
    for part in PurePosixPath(name).parts:
        node = node["files"][part]
        if not isinstance(node, dict) or "link" in node or node.get("unpacked"):
            raise ValueError
    length = node["size"]
    position = node["offset"]
    if (type(length) is not int or not 0 < length <= maximum
            or type(position) is not str or not re.fullmatch("[0-9]{1,16}", position)
            or offset + int(position) + length > size):
        raise ValueError
    stream.seek(offset + int(position))
    data = stream.read(length)
    if len(data) != length:
        raise ValueError
    return data


def archive_entry(stream, name):
    """Read only the packaged app manifest and approved HTML. Never extract or execute."""
    try:
        stream.seek(0, 2)
        size = stream.tell()
        stream.seek(0)
        tag, header, payload, length = struct.unpack("<IIII", stream.read(16))
        if (tag != 4 or header != payload + 4 or header > 32 * 1024 * 1024
                or not 0 <= header - 8 - length <= 3 or header + 8 >= size):
            raise ValueError
        files = json.loads(stream.read(length).decode("utf8"), object_pairs_hook=_unique)["files"]
        env = json.loads(_entry(stream, files, header+8, size, "package.json", 1024*1024),
                         object_pairs_hook=_unique)
        if not isinstance(env.get("name"), str) or not env["name"].strip():
            raise ValueError
        return _entry(stream, files, header+8, size, name, 2*1024*1024)
    except (ValueError, TypeError, KeyError, AttributeError, struct.error, RecursionError):
        raise _Stop("UNSUPPORTED_PACKAGE") from None


def verify_package(root, rule):
    image = Path(root["image"])
    if (root["window_class"] != "Chrome_WidgetWin_1" or browser_name(image.name)
            or PureWindowsPath(root["image"]) != PureWindowsPath(rule["executable"])):
        raise _Stop("CHROMIUM_APP_MISMATCH")
    archive = image.parent.joinpath(*PurePosixPath(rule["archive"]).parts)
    try:
        for path, key in ((image, "exe_sha256"), (archive, "archive_sha256")):
            before = _check_file(path)
            with path.open("rb") as stream:
                if not os.path.samestat(before, os.fstat(stream.fileno())):
                    raise _Stop("PACKAGE_CHANGED")
                if _hash(stream, path == image) != rule[key]:
                    raise _Stop("PACKAGE_DIGEST_MISMATCH")
                if path == archive:
                    check_html(rule, archive_entry(stream, rule["entry"]))
            after = _check_file(path)
            if (not os.path.samestat(before, after) or before.st_size != after.st_size
                    or before.st_mtime_ns != after.st_mtime_ns):
                raise _Stop("PACKAGE_CHANGED")
    except (OSError, ValueError, OverflowError, RecursionError):
        raise _Stop("PACKAGE_UNAVAILABLE") from None
    return str(archive.joinpath(*PurePosixPath(rule["entry"]).parts))
