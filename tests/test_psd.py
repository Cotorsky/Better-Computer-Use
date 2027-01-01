import os
import struct
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from bcu.psd import inspect_psd


class PsdTests(TestCase):
    def test_header(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, BCU_PSD_ROOT=tmp):
            for version, ext, length in [(1,"psd",4),(2,"psb",8)]:
                file = Path(tmp)/("sample."+ext)
                sample = struct.pack(">4sH6sHIIHH",b"8BPS",version,bytes(6),3,1,1,8,3)+bytes(8+length+5)
                file.write_bytes(sample)
                value = inspect_psd(file.name)
                self.assertEqual(value["format"],ext.upper())
                self.assertEqual(value["channels"],3)
                self.assertEqual(file.read_bytes(),sample)
                file.write_bytes(sample[:26]+b"\\xff"*2)
                self.assertFalse(inspect_psd(file.name)["ok"])

    def test_path(self):
        for name in ("../x.psd","doc.txt","drive:name.psb","dir/abc.psd"):
            self.assertFalse(inspect_psd(name)["ok"])
