"""Scalar Scintilla model. No native applications are touched in this suite."""

from contextlib import contextmanager
import unittest
from unittest.mock import Mock, patch

from bcu import editor


class Model:
    def __init__(self, initial="样本🎈"):
        self.data = bytearray(initial.encode())
        self.identity = (9, 10, "private-path")
        self.write_attempted = False
        self.writes = []
        self.focus_changes = self.foreground_changes = 0
        self.concurrency = None
        self.fields = {"buffer": 101, "version": (8 << 16) + 991, "encoding": 65001,
                       "caret": len(self.data), "anchor": len(self.data), "first": 0,
                       "page": 3, "selections": 1, "all_visible": 1, "undo": 1,
                       "end_at_last": 1, "unicode_supported": 1}
        self.on_change = None

    def get(self, key, value=0):
        if key == "size":
            return len(self.data)
        if key == "characters":
            return len(self.data[:value].decode())
        if key == "position":
            return len(self.data.decode()[:value].encode())
        if key == "byte":
            return self.data[value]
        if key == "lines":
            return self.data.count(b"\n") + 1
        if key == "display":
            return value
        if key == "wrap_count":
            return 1
        return self.fields.get(key, 0)

    def change(self, op, first, second=0):
        self.writes.append((op, first, second))
        self.write_attempted = True
        if op == "scroll":
            self.fields["first"] = first
        elif op == "select":
            self.fields.update(anchor=first, caret=second)
        elif op == "unicode":
            self.data.extend(chr(first).encode())
            self.fields.update(caret=len(self.data), anchor=len(self.data), modified=1)
        else:
            raise AssertionError("unexpected operation")
        if self.on_change:
            self.on_change()

    def check(self):
        pass

    def ensure(self):
        pass

    @contextmanager
    def watch(self, *_):
        yield self.check


class EditorTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(editor.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.model = Model()
        self.window = Mock(pid=100)

    def run_action(self, action, guard=None, **params):
        with patch.object(editor, "_Editor", return_value=self.model):
            return editor.editor_action(self.window, "editor." + action,
                                        {"child_hwnd": 123, **params}, guard)

    def test_control_characters_shortcuts_and_unexpected_fields_are_rejected(self):
        for text in ("", "a\nb", "\r", "\t", "a\x00", "\x1b", "x\x7f", "\ud800",
                     "中\u200d", "a\u2028", "x" * 65, "(", "'", None):
            self.assertFalse(self.run_action("append", text=text)["ok"])
        self.assertFalse(self.run_action("append", text="ok", wparam=1)["ok"])
        self.assertFalse(self.run_action("select", start=True, end=2)["ok"])
        self.assertFalse(self.run_action("select", start=2, end=1)["ok"])
        self.assertFalse(self.run_action("scroll", first_line=-1)["ok"])
        self.assertFalse(self.run_action("invoke", message=0x102)["ok"])
        self.assertFalse(self.model.writes)

    def test_private_previews_and_readback_of_chinese_and_non_bmp(self):
        preview = self.run_action("append", text="中文🌟")
        self.assertFalse(self.model.writes)
        report = self.run_action("append", preview["guard"], text="中文🌟")
        self.assertTrue(report["verified"])
        self.assertEqual(self.model.data.decode(), "样本🎈中文🌟")
        self.assertEqual(len(self.model.writes), 3)
        self.assertEqual(self.model.writes[-1], ("unicode", ord("🌟"), 0))
        for value in ("private-path", "样本", "中文"):
            self.assertNotIn(value, str((preview, report)))

    def test_byte_offset_conversion_is_checked_both_ways(self):
        preview = self.run_action("select", start=1, end=3)
        report = self.run_action("select", preview["guard"], start=1, end=3)
        self.assertTrue(report["verified"])
        self.assertEqual(self.model.writes, [("select", 3, 10)])
        self.assertFalse(self.run_action("select", start=0, end=0)["ok"])

    def test_non_roundtripping_position_is_not_guessed(self):
        old = self.model.get
        self.model.get = lambda k, n=0: 0 if k == "position" and n == 1 else old(k, n)
        result = self.run_action("select", start=1, end=3)
        self.assertEqual(result["error"], "POSITION_NOT_ROUNDTRIPPABLE")
        self.assertFalse(self.model.writes)

    def test_same_size_document_change_invalidates_append(self):
        preview = self.run_action("append", text="你好")
        self.model.data[:] = "示例🎈".encode()
        result = self.run_action("append", preview["guard"], text="你好")
        self.assertEqual(result["error"], "EDITOR_PREVIEW_STALE")
        self.assertFalse(self.model.writes)

    def test_tab_change_and_different_text_invalidate_append(self):
        preview = self.run_action("append", text="中")
        self.assertFalse(self.run_action("append", preview["guard"], text="文")["ok"])
        self.model.fields["buffer"] += 1
        self.assertFalse(self.run_action("append", preview["guard"], text="中")["ok"])
        self.assertFalse(self.model.writes)

    def test_unsupported_modes_and_large_text_are_rejected(self):
        for key, value in (("readonly", 1), ("overtype", 1), ("caret", 0), ("undo", 0),
                           ("unicode_supported", 0), ("completion", 1), ("calltip", 1),
                           ("mode", 1), ("selections", 2), ("virtual_caret", 1),
                           ("encoding", 936), ("pane", 1), ("macro", 1), ("macro", 3)):
            self.model = Model()
            self.model.fields[key] = value
            self.assertFalse(self.run_action("append", text="文")["ok"], key)
            self.assertFalse(self.model.writes)
        self.model = Model("x" * 2049)
        self.assertFalse(self.run_action("append", text="文")["ok"])

    def test_interruption_after_first_scalar_never_retries(self):
        preview = self.run_action("append", text="中文")
        self.model.on_change = lambda: self.model.fields.update(completion=1)
        response = self.run_action("append", preview["guard"], text="中文")
        self.assertTrue(response["outcome_unknown"])
        self.assertEqual(len(self.model.writes), 1)

    def test_corrupted_prefix_is_not_reported_as_success(self):
        preview = self.run_action("append", text="文")
        self.model.on_change = lambda: self.model.data.__setitem__(slice(0, 3), "坏".encode())
        response = self.run_action("append", preview["guard"], text="文")
        self.assertTrue(response["outcome_unknown"])
        self.assertEqual(response["error"], "APPEND_VERIFICATION_FAILED")

    def test_precise_scroll_refuses_unreachable_or_folded_lines(self):
        self.model = Model("a\n" * 10)
        self.assertFalse(self.run_action("scroll", first_line=9)["ok"])
        preview = self.run_action("scroll", first_line=6)
        response = self.run_action("scroll", preview["guard"], first_line=6)
        self.assertEqual(response["after"]["first_line"], 6)
        self.model.fields["all_visible"] = 0
        self.assertFalse(self.run_action("scroll", first_line=4)["ok"])

    def test_status_never_reads_the_document(self):
        old = self.model.get
        self.model.get = lambda k, n=0: self.fail("read byte") if k == "byte" else old(k, n)
        with patch.object(editor, "_Editor", return_value=self.model):
            status = editor.editor_status(self.window, 123)
        self.assertTrue(status["ok"])
        self.assertEqual(status["state"]["characters"], 3)
        self.assertNotIn("样本", str(status))
