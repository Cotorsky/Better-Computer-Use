"""Bounded read-only PSD/PSB metadata. Never render an image or run Photoshop."""
import os
import stat
import struct
from ._appfiles import configured_path, local_path
from .policy import denied

MODES = {0:"bitmap",1:"grayscale",2:"indexed",3:"RGB",4:"CMYK",7:"multichannel",
         8:"duotone",9:"Lab"}


def _inspect(stream, size):
    signature, version, reserved, channels, height, width, depth, mode = struct.unpack(
        ">4sH6sHIIHH", stream.read(26))
    if (signature != b"8BPS" or version not in (1,2) or any(reserved)
            or not 1<=channels<=56 or mode not in MODES or depth not in (1,8,16,32)
            or min(width,height)<1 or max(width,height)>(30000 if version==1 else 300000)):
        return denied("INVALID_PSD_HEADER")
    for _ in range(2):
        length = struct.unpack(">I",stream.read(4))[0]
        if length > size-stream.tell():
            return denied("TRUNCATED_PSD")
        stream.seek(length, 1)
    length_size = 4 if version==1 else 8
    def number():
        return struct.unpack(">I" if version==1 else ">Q",stream.read(length_size))[0]
    length = number()
    end = stream.tell()+length
    if end+2>size:
        return denied("TRUNCATED_PSD")
    count = None
    if length:
        if length < length_size:
            return denied("INVALID_LAYER_BLOCK")
        n = number()
        if n > end-stream.tell() or n==1:
            return denied("INVALID_LAYER_BLOCK")
        if n:
            count = abs(struct.unpack(">h",stream.read(2))[0])
            if count > (n-2)//34:
                return denied("INVALID_LAYER_BLOCK")
    stream.seek(end)
    if struct.unpack(">H",stream.read(2))[0] not in (0,1,2,3):
        return denied("INVALID_COMPRESSION")
    return dict(ok=True,format="PSD" if version==1 else "PSB",width=width,height=height,
                channels=channels,bits_per_channel=depth,color_mode=MODES[mode],
                main_block_layer_count=count,coverage="header_and_primary_layer_count_only")


def inspect_psd(file):
    try:
        name=local_path(file)
        if name.name!=file or name.suffix.casefold() not in (".psd",".psb"):
            return denied("EXPECTED_PSD_FILENAME")
        root=configured_path("BCU_PSD_ROOT").resolve(strict=True)
        target=root/name
        info=target.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or target.is_symlink()
                or getattr(info,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT
                or target.resolve(strict=True).parent!=root):
            return denied("UNSAFE_FILE")
        with target.open("rb") as f:
            start=os.fstat(f.fileno())
            if start.st_ino!=info.st_ino:
                return denied("FILE_CHANGED")
            result=_inspect(f,start.st_size)
            after=os.fstat(f.fileno())
            if start.st_size!=after.st_size or start.st_mtime_ns!=after.st_mtime_ns:
                return denied("FILE_CHANGED")
        return result
    except (OSError,struct.error,ValueError):
        return denied("PSD_UNAVAILABLE_OR_INVALID")
