"""Create a new value-only workbook in a private Excel instance. No document input."""
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from ._appfiles import local_path, configured_path
from .policy import denied


def _validate(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
        raise ValueError("EXPECTED_1_TO_1000_ROWS")
    if not isinstance(rows[0], list) or not 1 <= len(rows[0]) <= 64:
        raise ValueError("EXPECTED_1_TO_64_COLUMNS")
    for row in rows:
        if not isinstance(row, list) or len(row) != len(rows[0]):
            raise ValueError("RAGGED_ROWS")
        for value in row:
            if value is None or type(value) is bool:
                continue
            if type(value) in (int, float):
                if abs(value) >= 1e15 or not math.isfinite(value):
                    raise ValueError("NUMBER_OUT_OF_RANGE")
            elif isinstance(value, str):
                if (not value or len(value) > 4096 or value.lstrip().startswith(("=", "+", "-", "@", "'"))
                        or any(ord(ch) < 32 or 0xd800 <= ord(ch) <= 0xdfff for ch in value)):
                    raise ValueError("USE_PLAIN_TEXT_OR_NULL")
            else:
                raise ValueError("INVALID_CELL_TYPE")


def new_workbook(rows, destination="", expected_sha256=""):
    try:
        _validate(rows)
        body = json.dumps(rows, separators=(",", ":"), allow_nan=False).encode("ascii")
        if len(body) > 2_000_000:
            return denied("TOO_MUCH_DATA")
        digest = hashlib.sha256(body).hexdigest()
        summary = dict(ok=True, rows=len(rows), columns=len(rows[0]), data_sha256=digest,
                       exported=False)
        if not destination:
            return summary
        if digest != expected_sha256:
            return denied("PREVIEW_AGAIN")
        name = local_path(destination)
        if name.name != destination or name.suffix.lower() != ".xlsx":
            return denied("EXPECTED_XLSX_FILENAME")
        root = configured_path("BCU_EXCEL_ROOT").resolve(strict=True)
        dest = root / name
        if os.path.lexists(dest):
            return denied("DESTINATION_EXISTS")
        if os.name != "nt":
            return denied("WINDOWS_REQUIRED")
        with tempfile.TemporaryDirectory(dir=root, prefix="bcu-") as tmp:
            stage = Path(tmp) / "values.xlsx"
            worker = Path(__file__).resolve().with_name("_excel_worker.py")
            result = subprocess.run([sys.executable, "-I", str(worker), str(stage)], input=body,
                                    capture_output=True, timeout=45,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                return denied("EXCEL_WORKER_FAILED")
            report = json.loads(result.stdout)
            if not report.get("verified") or report.get("foreground_changes_seen") != 0:
                return report
            summary.update(report, exported=True, destination=name.name,
                           output_sha256=hashlib.sha256(stage.read_bytes()).hexdigest())
            stage.rename(dest)  # Windows rename rejects a racing existing destination.
            return summary
    except subprocess.TimeoutExpired:
        return denied("EXCEL_TIMEOUT_CHECK_BEFORE_RETRY")
    except FileExistsError:
        return denied("DESTINATION_EXISTS")
    except ValueError as exc:
        return denied(str(exc))
    except OSError:
        return denied("WORKBOOK_IO_FAILED")
