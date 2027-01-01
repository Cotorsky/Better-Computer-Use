"""Local identity checks for the running Everything 1.4.1 IPC server."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import PureWindowsPath
import stat
import uuid

from ._appfiles import configured_path
from .everything import _Refused


_P, _U, _I = ct.c_void_p, ct.c_uint32, ct.c_int32
_W = ct.c_wchar_p
_CLASS = "EVERYTHING_TASKBAR_NOTIFICATION"
_PUBLISHERS = {"voidtools", "voidtools pty ltd", "david carpenter"}


def _bind(lib, name, result, *types):
    func = getattr(lib, name)
    func.argtypes, func.restype = types, result
    return func


def _check_metadata(product, version, signer):
    if (product.casefold() != "everything" or version[:2] != (1, 4)
            or version[2] < 1 or signer.casefold() not in _PUBLISHERS):
        raise _Refused("EVERYTHING_IDENTITY_MISMATCH")


def _metadata(path):
    dll = ct.WinDLL("version", winmode=0x800)
    size = _bind(dll, "GetFileVersionInfoSizeW", _U, _W, _P)(str(path), None)
    if not 52 <= size <= 1_048_576:
        raise _Refused("EVERYTHING_IDENTITY_MISMATCH")
    data = ct.create_string_buffer(size)
    if not _bind(dll, "GetFileVersionInfoW", _I, _W, _U, _U, _P)(str(path), 0, size, data):
        raise _Refused("EVERYTHING_IDENTITY_MISMATCH")
    query = _bind(dll, "VerQueryValueW", _I, _P, _W, _P, _P)

    def read(key):
        value, length = _P(), _U()
        if not query(data, key, ct.byref(value), ct.byref(length)):
            raise _Refused("EVERYTHING_IDENTITY_MISMATCH")
        base = ct.addressof(data)
        width = 2 if key.startswith("\\StringFileInfo\\") else 1
        if not value.value or not base <= value.value <= base + len(data) - length.value * width:
            raise _Refused("EVERYTHING_IDENTITY_MISMATCH")
        return value.value, length.value

    pointer, length = read("\\")
    if length < 52 or not pointer:
        raise _Refused("EVERYTHING_IDENTITY_MISMATCH")
    header = (_U * 4).from_address(pointer)
    if header[0] != 0xfeef04bd:
        raise _Refused("EVERYTHING_IDENTITY_MISMATCH")
    version = (header[2] >> 16, header[2] & 0xffff, header[3] >> 16, header[3] & 0xffff)
    pointer, length = read(r"\VarFileInfo\Translation")
    if length < 4 or not pointer:
        raise _Refused("EVERYTHING_IDENTITY_MISMATCH")
    lang, codepage = (ct.c_uint16 * 2).from_address(pointer)
    pointer, length = read(f"\\StringFileInfo\\{lang:04x}{codepage:04x}\\ProductName")
    if not pointer or not 1 <= length <= 128:
        raise _Refused("EVERYTHING_IDENTITY_MISMATCH")
    return ct.wstring_at(pointer, length).rstrip("\0"), version


class _TrustFile(ct.Structure):
    _fields_ = [("size", _U), ("path", _W), ("file", _P), ("known", _P)]


class _TrustData(ct.Structure):
    _fields_ = [("size", _U), ("policy", _P), ("sip", _P), ("ui", _U),
                ("revocation", _U), ("choice", _U), ("file", _P), ("action", _U),
                ("state", _P), ("url", _W), ("flags", _U), ("context", _U), ("settings", _P)]


class _ProviderCert(ct.Structure):
    _fields_ = [("size", _U), ("cert", _P)]


def _publisher(path):
    """Validate Authenticode with local cached trust, no UI or network retrieval."""
    trust = ct.WinDLL("wintrust", winmode=0x800)
    crypto = ct.WinDLL("crypt32", winmode=0x800)
    verify = _bind(trust, "WinVerifyTrust", _I, _P, _P, _P)
    provider = _bind(trust, "WTHelperProvDataFromStateData", _P, _P)
    signer = _bind(trust, "WTHelperGetProvSignerFromChain", _P, _P, _U, _I, _U)
    leaf = _bind(trust, "WTHelperGetProvCertFromChain", _P, _P, _U)
    display = _bind(crypto, "CertGetNameStringW", _U, _P, _U, _U, _P, wt.LPWSTR, _U)
    action = (ct.c_ubyte * 16).from_buffer_copy(
        uuid.UUID("00aac56b-cd44-11d0-8cc2-00c04fc295ee").bytes_le)
    file = _TrustFile(ct.sizeof(_TrustFile), str(path))
    data = _TrustData(ct.sizeof(_TrustData), None, None, 2, 0, 1, ct.addressof(file), 1)
    data.flags = 0x1000 | 0x10  # WTD_CACHE_ONLY_URL_RETRIEVAL | WTD_REVOCATION_CHECK_NONE
    try:
        if verify(_P(-1), action, ct.byref(data)) != 0 or not data.state:
            raise _Refused("EVERYTHING_SIGNATURE_UNTRUSTED")
        info = provider(data.state)
        signed = signer(info, 0, 0, 0) if info else None
        entry = leaf(signed, 0) if signed else None
        if not entry:
            raise _Refused("EVERYTHING_SIGNATURE_UNTRUSTED")
        cert = _ProviderCert.from_address(entry)
        if cert.size < ct.sizeof(_ProviderCert) or not cert.cert:
            raise _Refused("EVERYTHING_SIGNATURE_UNTRUSTED")
        label = ct.create_unicode_buffer(256)
        if not 1 < display(cert.cert, 4, 0, None, label, len(label)) < len(label):
            raise _Refused("EVERYTHING_SIGNATURE_UNTRUSTED")
        return label.value
    finally:
        data.action = 2  # WTD_STATEACTION_CLOSE, even for failed verification.
        verify(_P(-1), action, ct.byref(data))


def _sid(kernel, process):
    adv = ct.WinDLL("advapi32", winmode=0x800)
    token, size = _P(), _U()
    if not _bind(adv, "OpenProcessToken", _I, _P, _U, _P)(process, 8, ct.byref(token)):
        raise _Refused("EVERYTHING_USER_UNAVAILABLE")
    try:
        info = _bind(adv, "GetTokenInformation", _I, _P, _U, _P, _U, _P)
        info(token, 1, None, 0, ct.byref(size))
        if not ct.sizeof(_P) <= size.value <= 65536:
            raise _Refused("EVERYTHING_USER_UNAVAILABLE")
        data = ct.create_string_buffer(size.value)
        if not info(token, 1, data, len(data), ct.byref(size)):
            raise _Refused("EVERYTHING_USER_UNAVAILABLE")
        sid, start = _P.from_buffer(data).value, ct.addressof(data)
        if not sid or not start <= sid <= start + len(data) - 8:
            raise _Refused("EVERYTHING_USER_UNAVAILABLE")
        length = _bind(adv, "GetLengthSid", _U, _P)(sid)
        if not 8 <= length <= 68 or sid + length > start + len(data):
            raise _Refused("EVERYTHING_USER_UNAVAILABLE")
        return ct.string_at(sid, length)
    finally:
        _bind(kernel, "CloseHandle", _I, _P)(token)


def _file_id(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _configured(kernel):
    try:
        path = configured_path("BCU_EVERYTHING_EXE")
        if (path.name.casefold() != "everything.exe" or len(path.drive) != 2
                or _bind(kernel, "GetDriveTypeW", _U, _W)(path.anchor) != 3):
            raise ValueError
        # Reject links, reparse points, remote/cloud-backed and non-regular files.
        for part in [*reversed(path.parents), path]:
            info = part.lstat()
            if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError
        return path
    except (OSError, ValueError):
        raise _Refused("EVERYTHING_INVALID_CONFIG") from None


def _owner(user, hwnd):
    pid = _U()
    tid = _bind(user, "GetWindowThreadProcessId", _U, _P, _P)(hwnd, ct.byref(pid))
    if not tid or not pid.value:
        raise _Refused("EVERYTHING_TARGET_CHANGED")
    return tid, pid.value


def _ipc_window(user):
    find = _bind(user, "FindWindowExW", _P, _P, _P, _W, _W)
    hwnd = find(None, None, _CLASS, None)
    if not hwnd:
        raise _Refused("EVERYTHING_NOT_RUNNING")
    if find(None, hwnd, _CLASS, None):
        raise _Refused("AMBIGUOUS_EVERYTHING_INSTANCE")
    return hwnd


class _Target:
    def __init__(self, user, kernel, hwnd, pid, tid, process, path, stamp):
        self.user, self.kernel, self.hwnd = user, kernel, hwnd
        self.pid, self.tid, self.process = pid, tid, process
        self.path, self.stamp = path, stamp

    def check(self):
        name = ct.create_unicode_buffer(256)
        status = _U()
        if (not _bind(self.kernel, "GetExitCodeProcess", _I, _P, _P)(self.process, ct.byref(status))
                or status.value != 259 or _ipc_window(self.user) != self.hwnd
                or _owner(self.user, self.hwnd) != (self.tid, self.pid)
                or not _bind(self.user, "GetClassNameW", _I, _P, wt.LPWSTR, _I)(self.hwnd, name, len(name))
                or name.value != _CLASS
                or _bind(self.user, "IsWindowVisible", _I, _P)(self.hwnd)
                or self.stamp != _file_id(self.path)):
            raise _Refused("EVERYTHING_TARGET_CHANGED")


@contextmanager
def verified_server():
    """Check the one configured executable and its hidden IPC endpoint before any request."""
    user, kernel = ct.WinDLL("user32"), ct.WinDLL("kernel32")
    path = _configured(kernel)
    stamp = _file_id(path)
    hwnd = _ipc_window(user)
    tid, pid = _owner(user, hwnd)
    process = _bind(kernel, "OpenProcess", _P, _U, _I, _U)(0x1000, 0, pid)
    if not process:
        raise _Refused("EVERYTHING_IDENTITY_MISMATCH")
    try:
        name = ct.create_unicode_buffer(32768)
        size = _U(len(name))
        current = _bind(kernel, "GetCurrentProcess", _P)()
        if (not _bind(kernel, "QueryFullProcessImageNameW", _I, _P, _U, wt.LPWSTR, _P)(
                process, 0, name, ct.byref(size))
                or PureWindowsPath(name.value) != PureWindowsPath(str(path))
                or _sid(kernel, process) != _sid(kernel, current)):
            raise _Refused("EVERYTHING_IDENTITY_MISMATCH")
        _check_metadata(*_metadata(path), _publisher(path))
        target = _Target(user, kernel, hwnd, pid, tid, process, path, stamp)
        target.check()
        yield target
    finally:
        _bind(kernel, "CloseHandle", _I, _P)(process)
