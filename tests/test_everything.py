"""Never resolve a real Everything window or query a real user index in this suite."""
from __future__ import annotations

import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from bcu import everything as api
from bcu import everything_identity as identity
from bcu import everything_native as ipc

if __package__:
    from .test_everything_fixture import packed, synthetic_server
else:
    from test_everything_fixture import packed, synthetic_server


class ProtocolTests(unittest.TestCase):
    def test_count_only_is_the_default(self):
        wire = api._packet("中文 报告", 0, 123, 456)
        self.assertEqual(struct.unpack_from("<7I", wire), (123, 456, 0, 0, 0, 1, 1))
        self.assertEqual(wire[28:].decode("utf-16-le"), 'file: "中文 报告"\0')
        self.assertEqual(api._parse_reply(packed([], 12345), "中文 报告", 0),
                         {"ok": True, "count": 12345})

    def test_request_operators_wildcards_paths_and_empty_queries_rejected(self):
        values = ["", " ", None, True, "a" * 129, "𠀀" * 65, "abc\tdef", '"name"',
                  "content:secret", "file:", "regex:.", "parent:c", "a*b", "x?", r"a\b",
                  "a/b", "a|b", "!secret", "foo<bar>", "ext:txt", "C:\\", "..", "...",
                  "-test-run!", "a\0b", "%TEMP%", "abc\u202eexe", "foo＊", "a：b",
                  "foo\ud800", "x\ny", " abc", "example ", "foo..bar"]
        with patch.object(subprocess, "run") as worker:
            for query in values:
                with self.subTest(query=repr(query)):
                    answer = api.everything_search(query)
                    self.assertEqual(answer["error"], "LITERAL_FILENAME_REQUIRED")
            for maximum in (-1, 11, 1.0, "1", True, None):
                self.assertEqual(api.everything_search("hello", maximum)["error"],
                                 "INVALID_EVERYTHING_LIMIT")
            worker.assert_not_called()

    def test_filename_return_preserves_unicode_and_homonyms_without_paths(self):
        names = ["会议计划.mp4", "会议计划.mp4", "会议计划🌟.txt"]
        reply = api._parse_reply(packed(names, 7), "会议计划", 3)
        self.assertEqual(reply, {"ok": True, "count": 7, "names": names})
        self.assertEqual(api._parse_reply(packed([], 0), "报告", 5)["names"], [])
        self.assertEqual(api._parse_reply(packed(["Résumé.txt"]), "resume", 1)["names"],
                         ["Résumé.txt"])

    def test_refuses_paths_contents_control_chars_and_unrelated_results(self):
        for name in ("C:\\Folder\\草稿", "../草稿", "草稿:content", "草稿\0xx",
                     "草稿\nnote", "草稿\u202eexe", "草稿 ", "missing", "草稿" * 128):
            with self.subTest(name=repr(name)), self.assertRaises(api._Refused):
                api._parse_reply(packed([name]), "草稿", 1)

    def test_malformed_packets_cannot_leak_partial_names(self):
        valid = packed(["first", "first2"])
        def modify(offset, integer):
            buf = bytearray(valid)
            struct.pack_into("<I", buf, offset, integer)
            return buf

        for data in (b"", b"a" * 9000, valid[:-1], valid + b"extra",
                     modify(0, 0xffffffff), modify(4, 8), modify(8, 9), modify(12, 3),
                     modify(16, 8), modify(20, 1), modify(24, 0),
                     modify(24, 0xfffffffd), modify(32, 36), modify(36, 10000),
                     valid[:-4] + b"\0\xd8\0\0"):
            with self.subTest(length=len(data)), self.assertRaises(api._Refused):
                api._parse_reply(data, "first", 2)
        with self.assertRaises(api._Refused):
            api._parse_reply(valid, "first", 0)

    def test_reply_tag_and_sender_are_validated_before_copying(self):
        target = Mock(pid=42)
        header = ipc._CopyData(77, 20, 1)
        with patch.object(ipc, "_owner", return_value=(7, 99)), patch.object(ipc.ct, "string_at") as read:
            for token, sender in ((76, 0), (77, 9000)):
                with self.assertRaisesRegex(api._Refused, "EVERYTHING_REPLY_MISMATCH"):
                    ipc._accept(target, token, sender, header, 0)
            header.size = 2000
            with self.assertRaisesRegex(api._Refused, "INVALID_EVERYTHING_REPLY"):
                ipc._accept(target, 77, 0, header, 0)
            read.assert_not_called()


class IdentityTests(unittest.TestCase):
    def test_scripts_remote_paths_and_wrong_image_are_rejected_before_lookup(self):
        for candidate in ("relative.exe", r"C:\Example\es.exe", r"C:\Example\Everything.ps1",
                          r"\\remote\share\Everything.exe", r"C:\Example\..\Everything.exe"):
            with (self.subTest(candidate=candidate),
                  patch.dict(os.environ, BCU_EVERYTHING_EXE=candidate),
                  patch.object(identity, "_bind", side_effect=AssertionError("No native lookup"))):
                with self.assertRaisesRegex(api._Refused, "EVERYTHING_INVALID_CONFIG"):
                    identity._configured(None)

    def test_signed_wrong_product_or_unsupported_version_must_not_be_used(self):
        identity._check_metadata("Everything", (1, 4, 1, 123), "voidtools PTY LTD")
        for product, version, vendor in [
            ("Everything", (1, 4, 1, 5), "Other publisher"),
            ("Other", (1, 4, 1, 5), "voidtools"),
            ("Everything", (1, 5, 0, 9), "voidtools"),
            ("Everything", (1, 4, 0, 9), "voidtools"),
        ]:
            with self.assertRaisesRegex(api._Refused, "EVERYTHING_IDENTITY_MISMATCH"):
                identity._check_metadata(product, version, vendor)

    def test_missing_config_never_searches(self):
        with patch.dict(os.environ, BCU_EVERYTHING_EXE=""), patch.object(subprocess, "run") as worker:
            self.assertEqual(api.everything_search("project")["error"], "EVERYTHING_NOT_CONFIGURED")
            worker.assert_not_called()

    def test_ambiguous_or_missing_ipc_class_is_refused(self):
        for visible in ((0,), (101, 102)):
            with patch.object(identity, "_bind", return_value=Mock(side_effect=visible)) as bind:
                with self.assertRaises(api._Refused):
                    identity._ipc_window(None)
                bind.assert_called_once()

    def test_stale_or_wrong_owner_is_not_queried(self):
        with (patch.object(ipc, "verified_server") as server,
              patch.object(ipc, "_exchange") as exchange):
            server.return_value.__enter__.side_effect = api._Refused("EVERYTHING_TARGET_CHANGED")
            result = api._worker("private", 0)
            self.assertEqual(result, {"ok": False, "error": "EVERYTHING_TARGET_CHANGED"})
            exchange.assert_not_called()

    def test_api_failure_does_not_return_query_or_private_exception(self):
        with patch.object(ipc, "search", side_effect=OSError("sensitive path and query")):
            self.assertEqual(api._worker("private", 0), {"ok": False, "error": "EVERYTHING_UNAVAILABLE"})


class WorkerTests(unittest.TestCase):
    def setUp(self):
        for item in [patch.dict(os.environ, BCU_EVERYTHING_EXE="configured-but-never-run"),
                     patch.object(api.sys, "platform", "win32"),
                     patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True)]:
            item.start()
            self.addCleanup(item.stop)

    def test_query_does_not_appear_in_argv_and_count_only_never_returns_names(self):
        result = {"ok": True, "count": 1, "names": ["秘密.txt"], "path": "/private"}
        with patch.object(subprocess, "run", return_value=Mock(stdout=json.dumps(result))) as run:
            self.assertEqual(api.everything_search("秘密"), {"ok": True, "count": 1})
            command = run.call_args.args[0]
            self.assertEqual(command[0], sys._base_executable)
            self.assertNotIn("秘密", str(command))
            self.assertNotIn("configured-but-never-run", str(command))
            self.assertEqual(json.loads(run.call_args.kwargs["input"]), ["秘密", 0])
            self.assertNotIn("shell", run.call_args.kwargs)
            self.assertEqual(run.call_count, 1)

    def test_unexpected_worker_fields_cannot_escape(self):
        for result in [{"ok": True, "count": True}, {"ok": True, "count": -1},
                       {"ok": True, "count": 1, "names": ["C:\\abc"]},
                       {"ok": True, "count": 1, "names": ["abc", "abc2"]},
                       {"ok": False, "error": "file C:\\secret"}]:
            with patch.object(subprocess, "run", return_value=Mock(stdout=json.dumps(result))):
                self.assertEqual(api.everything_search("abc", 1)["error"], "EVERYTHING_WORKER_FAILED")

    def test_timeout_does_not_retry(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 7)) as run:
            result = api.everything_search("Project X")
            self.assertEqual(result, {"ok": False, "error": "EVERYTHING_TIMEOUT"})
            run.assert_called_once()


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_TEST_EVERYTHING") == "1",
                     "Only a synthetic message-only IPC receiver. Never use the real index.")
class SyntheticIPCTests(unittest.TestCase):
    def test_server_identity_recheck_using_only_the_dedicated_test_process(self):
        with (patch.dict(os.environ, BCU_EVERYTHING_EXE=""),
              synthetic_server() as target,
              patch.object(identity, "_configured", return_value=Path(sys._base_executable).resolve()),
              patch.object(identity, "_ipc_window", return_value=target.hwnd),
              patch.object(identity, "_publisher", return_value="voidtools"),
              patch.object(identity, "_metadata", return_value=("Everything", (1, 4, 1, 999)))):
            # All window discovery is replaced with the sample's own HWND. The
            # genuine class name must fail the check on this synthetic endpoint.
            with patch.object(ipc, "_exchange") as send:
                with self.assertRaisesRegex(api._Refused, "EVERYTHING_TARGET_CHANGED"):
                    ipc.search("项目 说明", 0)
                send.assert_not_called()
            # Pin the synthetic class as well to exercise checks of the real PID,
            # process handle, token SID, versioned file identity and reply window.
            with patch.object(identity, "_CLASS", f"BCU.OnlySyntheticIndex.{target.pid}"):
                self.assertEqual(ipc.search("项目 说明", 1),
                                 {"ok": True, "count": 3, "names": ["项目 说明.txt"]})
        self.assertEqual(target.calls, [1])

    def test_offline_cross_process_unicode_ipc(self):
        # Explicitly disable the production provider. The helper uses a distinct
        # message-only class, checks its parent PID and serves three fixed names.
        with (patch.dict(os.environ, BCU_EVERYTHING_EXE=""),
              patch.object(identity, "_ipc_window", side_effect=AssertionError("no real lookup")),
              synthetic_server() as target):
            result = ipc._exchange(target, "项目 说明", 0)
            self.assertEqual(result, {"ok": True, "count": 3})
            result = ipc._exchange(target, "项目 说明", 2)
            self.assertEqual(result, {"ok": True, "count": 3,
                                      "names": ["项目 说明.txt", "项目 说明一览.pdf"]})
            result = ipc._exchange(target, "项目 说明", 10)
            self.assertEqual(result["count"], 3)
            self.assertEqual(len(result["names"]), 3)
        self.assertEqual(target.calls, [0, 2, 10])


if __name__ == "__main__":
    unittest.main()
