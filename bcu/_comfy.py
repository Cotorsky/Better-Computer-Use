"""Preview or copy typed scalar edits while keeping all other JSON bytes intact."""

import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from ._appfiles import configured_path, local_path, read_json_bytes

_MAX_BYTES = 8 * 1024 * 1024
_MAX_EDITS = 64
_MAX_FIELDS = 128
_SPACE = re.compile(r"[ \t\r\n]*")


def _index(text: str) -> tuple[dict, dict]:
    """Index scalar token spans. Never serialize the original document back to JSON."""
    def invalid_constant(_):
        raise ValueError("Non-finite JSON constant")

    decoder = json.JSONDecoder(parse_constant=invalid_constant)
    spans = {}
    count = 0

    def skip(i):
        return _SPACE.match(text, i).end()

    def parse(i, path):
        nonlocal count
        count += 1
        if len(path) > 64 or count > 200_000:
            raise ValueError("JSON exceeds depth or element limit")
        if i >= len(text):
            raise ValueError("Incomplete JSON")
        if text[i] not in "[{":
            value, end = decoder.raw_decode(text, i)
            spans[path] = (i, end, value)
            return value, end

        obj = text[i] == "{"
        result = {} if obj else []
        close = "}" if obj else "]"
        i = skip(i + 1)
        if text.startswith(close, i):
            return result, i + 1
        while True:
            if obj:
                if not text.startswith('"', i):
                    raise ValueError("Expected JSON key")
                key, i = decoder.raw_decode(text, i)
                key.encode("utf-8")
                if len(key) > 4096:
                    raise ValueError("JSON key exceeds the length limit")
                if key in result:
                    raise ValueError("Duplicate JSON key")
                i = skip(i)
                if not text.startswith(":", i):
                    raise ValueError("Missing colon")
                i = skip(i + 1)
            else:
                key = str(len(result))
            item, i = parse(i, (*path, key))
            if obj:
                result[key] = item
            else:
                result.append(item)
            i = skip(i)
            if text.startswith(close, i):
                return result, i + 1
            if not text.startswith(",", i):
                raise ValueError("Missing comma")
            i = skip(i + 1)

    data, end = parse(skip(0), ())
    if not isinstance(data, dict) or skip(end) != len(text):
        raise ValueError("Expected a single JSON object")
    return data, spans


def _kind(name, doc):
    if isinstance(doc.get("nodes"), list) and all(
        isinstance(n, dict) and "id" in n and isinstance(n.get("type"), str)
        for n in doc["nodes"]
    ):
        return "workflow"
    if doc and all(
        isinstance(n, dict) and isinstance(n.get("class_type"), str)
        and isinstance(n.get("inputs"), dict) for n in doc.values()
    ):
        return "api_workflow"
    if name.lower() == "comfy.settings.json" or any(k.startswith("Comfy.") for k in doc):
        return "settings"
    raise ValueError("Expected ComfyUI settings, workflow or API workflow JSON")


def _editable(kind, path):
    if kind == "workflow":
        return len(path) >= 4 and path[0] == "nodes" and path[2] in ("widgets_values", "pos")
    if kind == "api_workflow":
        # A link is an array [node, output]. Only direct scalar inputs are writable.
        return len(path) == 3 and path[1] == "inputs"
    return True


def _pointer(path):
    return "/" + "/".join(k.replace("~", "~0").replace("/", "~1") for k in path)


def _scalar_type(v):
    return {str: "string", int: "integer", float: "number", bool: "boolean"}.get(type(v))


def _publish(target: Path, data: bytes):
    # Publish only after finishing the write. Never replace an existing destination.
    stream = NamedTemporaryFile(dir=target.parent, prefix=".bcu-", delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            stream.write(data)
        if os.name == "nt":
            tmp.rename(target)  # Windows rename fails if target exists.
        else:
            os.link(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def comfy_json(source: str, changes: dict, destination: str = "", expected_sha256: str = "") -> dict:
    """Preview existing JSON Pointer scalar replacements, or export a verified new copy."""
    if not isinstance(changes, dict) or len(changes) > _MAX_EDITS:
        raise ValueError("Expected at most 64 JSON Pointer replacements")
    if not isinstance(destination, str) or not isinstance(expected_sha256, str):
        raise ValueError("Expected destination and expected_sha256 strings")
    if destination and not expected_sha256:
        raise ValueError("Export requires expected_sha256 from a preview")
    try:
        root = configured_path("BCU_COMFY_ROOT").resolve(strict=True)
        src = root / local_path(source)
        if src.is_symlink():
            raise ValueError("Source must not be a symlink")
        src = src.resolve(strict=True)
        if not root.is_dir() or not src.is_relative_to(root):
            raise ValueError("Source must be under BCU_COMFY_ROOT")
        raw = read_json_bytes(src, _MAX_BYTES)
        digest = hashlib.sha256(raw).hexdigest()
        if expected_sha256 and expected_sha256 != digest:
            raise ValueError("Source changed. Preview again.")
        text = raw.decode("utf-8")
        doc, spans = _index(text.removeprefix("\ufeff"))
        kind = _kind(src.name, doc)
        fields, edits = [], {}
        total = 0
        replacement_bytes = 0
        for path, (start, end, old) in spans.items():
            label = _scalar_type(old)
            if not label or not _editable(kind, path):
                continue
            pointer = _pointer(path)
            total += 1
            if len(fields) < _MAX_FIELDS and len(pointer) <= 512:
                fields.append({"path": pointer, "type": label})
            if pointer in changes:
                value = changes[pointer]
                if _scalar_type(value) != label:
                    raise ValueError("Replacement must match the existing scalar type")
                new = json.dumps(value, ensure_ascii=False, allow_nan=False)
                replacement_bytes += len(new.encode("utf-8"))
                if replacement_bytes > _MAX_BYTES:
                    raise ValueError("Replacements exceed the size limit")
                edits[pointer] = (start, end, new)
        if len(edits) != len(changes):
            raise ValueError("Unknown or protected JSON Pointer")

        body = text.removeprefix("\ufeff")
        chunks, changed = [text[:len(text)-len(body)]], []
        pos = 0
        for pointer, (start, end, new) in edits.items():
            if body[start:end] != new:
                chunks.extend([body[pos:start], new])
                pos = end
                changed.append(pointer)
        chunks.append(body[pos:])
        output = "".join(chunks).encode("utf-8")
        if len(output) > _MAX_BYTES:
            raise ValueError("Edited file exceeds the size limit")
        summary = {
            "kind": kind, "source_sha256": digest, "output_sha256": hashlib.sha256(output).hexdigest(),
            "editable_count": total, "fields": fields, "fields_truncated": len(fields) != total,
            "changed_paths": changed, "exported": False,
        }
        if destination:
            dest = local_path(destination)
            target = (src.parent if dest.parent == Path(".") else root) / dest
            if target.suffix.lower() != ".json" or target.parent.resolve(strict=True) != src.parent:
                raise ValueError("Export to a new .json file beside the source")
            if not changed:
                raise ValueError("Nothing changed")
            _publish(src.parent / target.name, output)
            summary.update(exported=True, destination=target.name)
        return summary
    except FileExistsError:
        raise ValueError("Destination exists. Choose a new name.") from None
    except (OSError, RuntimeError):
        raise ValueError("Cannot access the configured local JSON file") from None
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError("Expected valid UTF-8 JSON") from None
