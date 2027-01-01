"""Rule, protocol, stale-state and opt-in independent Win32 tests."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import json
import os
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import ANY, Mock, patch

from bcu import owner_rules as rules, owner_native as native, ownerdraw as api
from bcu import scroll

if __package__:
    from .test_owner_fixture import fixture, rules_for
else:
    from test_owner_fixture import fixture, rules_for


def _doc():
    return rules_for(r"C:\Example\Sample.exe")


def _parse(doc):
    return rules.parse_rules(json.dumps(doc, ensure_ascii=False).encode("utf-8"))


class OwnerRulesTests(unittest.TestCase):
    def test_exact_native_shapes(self):
        base = 0x40000000
        self.assertEqual(rules.candidates("ListBox", "ListBox", base | 0x10),
                         ["owner.scroll", "owner.select"])
        self.assertEqual(rules.candidates("SysListView32", "SysListView32", base | 0x401),
                         ["owner.reveal"])
        self.assertEqual(rules.candidates("SysTreeView32", "SysTreeView32", base),
                         ["owner.expand", "owner.collapse"])
        for kind, style in [("ListBox", 0x10), ("ListBox", base), ("ListBox", base | 0x20),
                            ("ListBox", base | 0x18), ("ListBox", base | 0x2010),
                            ("ListBox", base | 0x210), ("ListBox", base | 0x810),
                            ("SysTreeView32", base | 8), ("SysTreeView32", base | 0x100),
                            ("SysListView32", base | 0x1401), ("SysListView32", base | 0x601),
                            ("SysListView32", base | 0x400), ("SysListView32", base | 1),
                            ("Canvas", base | 0x10)]:
            self.assertEqual(rules.candidates(kind, kind, style), [])
        self.assertEqual(rules.candidates("ListBox", "Custom", base | 0x10), [])

    def test_exact_requests_only(self):
        for action, field, value in [
            ("owner.scroll", "lines", 0), ("owner.scroll", "lines", 11),
            ("owner.scroll", "lines", True), ("owner.select", "index", -1),
            ("owner.select", "index", "4"), ("owner.reveal", "index", 65535),
            ("owner.expand", "path", []), ("owner.expand", "path", [True]),
            ("owner.collapse", "path", [0] * 7), ("owner.expand", "path", [31, 31]),
            ("owner.expand", "path", [32]), ("owner.expand", "node", 123),
            ("owner.toggle", "path", [0]), ("owner.activate", "index", 0),
        ]:
            self.assertFalse(api.valid(action, {"child_hwnd": 100, field: value}))
        self.assertFalse(api.valid("owner.select", {"child_hwnd": 0xffff, "index": 0}))
        self.assertFalse(api.valid("owner.scroll", {"child_hwnd": 20, "lines": 1, "message": 5}))
        self.assertTrue(api.valid("owner.scroll", {"child_hwnd": 20, "lines": -10}))

    def test_duplicate_rules_and_malformed_documents(self):
        doc = _doc()
        rules_copy = deepcopy(doc)
        rules_copy["rules"].append(doc["rules"][0])
        for invalid in [rules_copy, {}, {"version": True, "rules": []},
                        {"version": 1, "rules": [], "unexpected": True}]:
            with self.assertRaisesRegex(scroll._Stop, "INVALID_OWNER_RULES"):
                _parse(invalid)
        with self.assertRaisesRegex(scroll._Stop, "INVALID_OWNER_RULES"):
            rules.parse_rules(b'{"version":1,"rules":[],"rules":[]}')
        self.assertEqual(len(_parse(doc)[0]), 5)

    def test_bad_target_and_unbounded_rules(self):
        for row, key, value in [
            (0, "executable", "relative.exe"), (0, "executable", r"\\server\share\sample.exe"),
            (0, "executable", r"C:\..\bad.exe"), (0, "window_class", "Anything*"),
            (0, "control_id", True), (0, "control_id", 1), (0, "max_lines", 11),
            (1, "indices", [1, True]), (1, "indices", [1, 1]),
            (2, "indices", list(range(65))), (3, "paths", [[]]), (3, "paths", [[1], [1]]),
            (3, "message", 1), (4, "paths", [[0] * 8]),
        ]:
            doc = _doc()
            doc["rules"][row][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(scroll._Stop):
                _parse(doc)

    def test_no_permissions_no_worker(self):
        window = SimpleNamespace(hwnd=10, pid=20)
        params = {"child_hwnd": 30, "index": 1}
        with (patch.object(subprocess, "run") as run,
              patch.dict(os.environ, BCU_OWNER_RULES="", BCU_WINDOW_ACTIONS="*")):
            result = api.owner_action(window, "owner.select", params)
            self.assertEqual(result["error"], "ACTION_DISABLED")
            os.environ["BCU_WINDOW_ACTIONS"] = "owner.select"
            self.assertEqual(api.owner_action(window, "owner.select", params)["error"],
                             "OWNER_RULE_REQUIRED")
            self.assertEqual(api.owner_action(window, "owner.select", params, {"node": 1})["error"],
                             "OWNER_PREVIEW_REQUIRED")
            run.assert_not_called()

    def test_rule_identity_and_values(self):
        rule = _doc()["rules"][0]
        root = dict(image=rule["executable"], window_class=rule["window_class"])
        with patch.object(rules, "load_rules", return_value=_parse(_doc())), patch.dict(
                os.environ, BCU_WINDOW_ACTIONS=",".join(api.ACTIONS)):
            self.assertTrue(rules.authorize(root, 101, "ListBox", "owner.scroll", {"lines": 8}))
            for target, cid, value in [
                (root, 102, 3), (root, 101, -9),
                ({**root, "image": r"C:\Other\Sample.exe"}, 101, 1),
                ({**root, "window_class": "Other"}, 101, 1),
            ]:
                with self.assertRaises(scroll._Stop):
                    rules.authorize(target, cid, "ListBox", "owner.scroll", {"lines": value})
            with self.assertRaisesRegex(scroll._Stop, "OWNER_VALUE_NOT_ALLOWED"):
                rules.authorize(root, 103, "SysTreeView32", "owner.expand", {"path": [2]})


class GuardModel:
    def __init__(self, kind="ListBox"):
        self.kind = kind
        self.write_attempted = False
        self.interrupted = False

    def identify(self, root, pid, child):
        return ({"image": _doc()["rules"][0]["executable"]},
                {"class_name": self.kind, "chain": [[child, 17, self.kind, 101]]})

    @contextmanager
    def watch(self, pid, child):
        def check():
            if self.interrupted:
                raise scroll._Stop("TARGET_FOCUS_CHANGED")
        yield check

    def background_only(self, pid):
        return 1


class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.d = GuardModel()
        self.current = dict(top=0, count=20, maximum=12, height=22, selected=1)
        self.state = Mock()
        self.state.read.side_effect = lambda action, params: deepcopy(self.current)
        self.state.change.side_effect = self.change
        self.rule = Mock(return_value="rule-a")
        for context in (patch.object(api, "State", return_value=self.state),
                        patch.object(api, "authorize", self.rule), patch.object(api.time, "sleep")):
            context.start()
            self.addCleanup(context.stop)

    def change(self, action, state, requested):
        self.d.write_attempted = True
        self.current["top"] = requested

    def tx(self, guard=None, lines=5):
        return api._transaction(self.d, 10, 22, 30, "owner.scroll",
                                {"child_hwnd": 30, "lines": lines}, guard)

    def test_preview_has_no_private_data_and_moves_once(self):
        preview = self.tx()
        self.assertNotIn("Sample.exe", str(preview))
        self.state.change.assert_not_called()
        applied = self.tx(preview["guard"])
        self.assertTrue(applied["verified"])
        self.assertTrue(applied["selection_preserved"])
        self.assertEqual(applied["after"], 5)
        with self.assertRaisesRegex(scroll._Stop, "OWNER_PREVIEW_STALE"):
            self.tx(preview["guard"])
        self.state.change.assert_called_once()

    def test_clamping_top_and_bottom(self):
        preview = self.tx(lines=-5)
        self.assertFalse(preview["change_needed"])
        self.assertFalse(self.tx(preview["guard"], -5)["changed"])
        self.state.change.assert_not_called()
        self.current["top"] = 11
        self.assertEqual(self.tx()["requested"], 12)

    def test_rules_or_intent_changed_before_commit(self):
        preview = self.tx()
        with self.assertRaisesRegex(scroll._Stop, "OWNER_PREVIEW_STALE"):
            self.tx(preview["guard"], 3)
        self.rule.side_effect = ["rule-a", "rule-b"]
        with self.assertRaisesRegex(scroll._Stop, "OWNER_RULES_CHANGED"):
            self.tx(preview["guard"])
        self.state.change.assert_not_called()

    def test_existing_selection_not_lost(self):
        preview = self.tx()
        self.current["selected"] = 4
        with self.assertRaisesRegex(scroll._Stop, "OWNER_PREVIEW_STALE"):
            self.tx(preview["guard"])
        self.state.change.assert_not_called()

    def test_no_retry_when_target_takes_focus(self):
        preview = self.tx()

        def take_focus(*args):
            self.d.interrupted = True
        self.state.change.side_effect = take_focus
        with self.assertRaisesRegex(scroll._Stop, "TARGET_FOCUS_CHANGED"):
            self.tx(preview["guard"])
        self.state.change.assert_called_once()

    def test_report_and_branch_rechecks(self):
        report = dict(count=99, selected=[1], top=0, page=10, focused=1)
        result = api._verified("owner.reveal", report, {**report, "top": 61}, 70)
        self.assertTrue(result["selection_preserved"])
        for delta in ({"top": 60}, {"selected": []}, {"focused": 3}, {"count": 98}):
            with self.assertRaises(scroll._Stop):
                api._verified("owner.reveal", report, {**report, **delta}, 70)
        tree = dict(count=5, chain=[1001], first_child=12345, selected=4321, expanded=False)
        result = api._verified("owner.expand", tree, {**tree, "expanded": True}, True)
        self.assertTrue(result["after"])
        self.assertNotIn("12345", str(result))
        with self.assertRaisesRegex(scroll._Stop, "OWNER_TREE_READBACK_FAILED"):
            api._verified("owner.expand", tree, {**tree, "first_child": 55, "expanded": True}, True)


class NativeSafetyTests(unittest.TestCase):
    def test_no_unsafe_messages_or_external_tree_handles(self):
        for kind in ("ListBox", "SysListView32", "SysTreeView32"):
            d = GuardModel(kind)
            d._send = Mock()
            ctl = native.State(d, 400, kind, lambda: None)
            for msg in (0x111, 0x100, 0x201, 0x0D, 0x302, 0x1132, 0x104D, 0x197, 0x186, 0x1013, 0x1102):
                with self.assertRaises(scroll._Stop):
                    ctl.ask(msg, 2, 500)
            self.assertFalse(ctl._allowed(native._TV_NEXT, native._CHILD, 500))
            d.write_attempted = True
            ctl.action = "owner.expand"
            self.assertFalse(ctl._allowed(native._TV_EXPAND, 2, 500))
            ctl.nodes.add(500)
            self.assertEqual(ctl._allowed(native._TV_EXPAND, 2, 500), kind == "SysTreeView32")
            for flags in (0, 1, 3, 0x8001):
                self.assertFalse(ctl._allowed(native._TV_EXPAND, flags, 500))
            d._send.assert_not_called()

    def test_tree_guard_rejects_first_expand_hidden_or_selected_descendant(self):
        control = native.State(GuardModel("SysTreeView32"), 30, "SysTreeView32", lambda: None)
        state = native._WARMED
        caret = 0

        def tree(msg, w=0, l=0):
            if msg == native._TV_STATE:
                return state
            if msg == native._TV_COUNT:
                return 3
            if msg == native._TV_NEXT:
                return {(native._ROOT, 0): 10, (native._CHILD, 10): 11,
                        (native._PARENT, 11): 10, (native._CARET, 0): caret}.get((w, l), 0)
            return 0
        control.ask = tree
        with self.assertRaisesRegex(scroll._Stop, "TREE_ANCESTOR_COLLAPSED"):
            control.read("owner.expand", {"path": [0, 0]})
        for state in (0, native._PARTIAL | native._WARMED):
            with self.assertRaisesRegex(scroll._Stop, "TREE_BRANCH_NOT_WARMED"):
                control.read("owner.expand", {"path": [0]})
        state = native._WARMED | native._EXPANDED
        caret = 11
        with self.assertRaisesRegex(scroll._Stop, "TREE_SELECTED_DESCENDANT"):
            control.read("owner.collapse", {"path": [0]})

    def test_no_retry_on_timeout(self):
        win = SimpleNamespace(hwnd=101, pid=123)
        with (patch.dict(os.environ, BCU_OWNER_RULES="dummy", BCU_WINDOW_ACTIONS="owner.expand"),
              patch.object(api.sys, "platform", "win32"),
              patch.object(subprocess, "CREATE_NO_WINDOW", 0, create=True),
              patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 6)) as run):
            result = api.owner_action(win, "owner.expand", {"child_hwnd": 200, "path": [0]},
                                      {"state": "a" * 64})
        self.assertTrue(result["outcome_unknown"])
        run.assert_called_once()


@unittest.skipUnless(sys.platform == "win32" and os.environ.get("BCU_TEST_OWNER") == "1",
                     "Only the independent no-activate owner-draw fixture")
class OwnerLiveTests(unittest.TestCase):
    def test_bound_window_actions_and_independent_readback(self):
        from bcu import desktop, live
        observer = scroll._Desktop()
        with fixture() as sample:
            key = desktop.bind_window(sample["hwnd"], sample["pid"])["binding"]
            plans = live.WindowPlans()
            try:
                with observer.watch(sample["pid"], sample["hwnd"]) as check:
                    def run(cid, action, expected_before, expected_after, **fields):
                        child = sample["children"][str(cid)]
                        plan = plans.preview(key, action, dict(child_hwnd=child, **fields))
                        self.assertTrue(plan.get("plan"), plan)
                        self.assertEqual(plan["preview"]["before"], expected_before)
                        self.assertNotIn("guard", plan["preview"])
                        self.assertNotIn("executable", str(plan))
                        check()
                        if action == "owner.select":
                            observer.expected_list_item = (child, fields["index"] + 1)
                        result = plans.apply(plan["plan"])
                        self.assertTrue(result.get("verified"), result)
                        self.assertEqual(result["after"], expected_after)
                        self.assertEqual(result["concurrency"]["target_thread_changes"], 0)
                        self.assertFalse(plans.apply(plan["plan"])["ok"])
                        check()
                        observer.expected_list_item = None
                        return result

                    for cid, action, fields, reason in [
                        (101, "owner.select", {"index": 6}, "OWNER_VALUE_NOT_ALLOWED"),
                        (101, "owner.scroll", {"lines": 9}, "OWNER_VALUE_NOT_ALLOWED"),
                        (102, "owner.select", {"index": 1}, "OWNER_ACTION_MISMATCH"),
                        (103, "owner.expand", {"path": [1]}, "TREE_BRANCH_NOT_WARMED"),
                        (103, "owner.expand", {"path": [0, 0]}, "TREE_ANCESTOR_COLLAPSED"),
                    ]:
                        denial = plans.preview(key, action, dict(child_hwnd=sample["children"][str(cid)],
                                                                **fields))
                        self.assertEqual(denial.get("error"), reason, denial)
                        self.assertNotIn("plan", denial)
                    self.assertTrue(run(101, "owner.scroll", 0, 5, lines=5)["selection_preserved"])
                    run(101, "owner.select", 1, 5, index=5)
                    report = run(102, "owner.reveal", 0, ANY, index=70)
                    self.assertTrue(report["selection_preserved"] and report["visible"])
                    self.assertGreater(report["after"], 0)
                    run(103, "owner.expand", False, True, path=[0])
                    again = run(103, "owner.expand", True, True, path=[0])
                    self.assertFalse(again["write_attempted"] or again["changed"])
                    run(103, "owner.expand", False, True, path=[0, 0])
                    run(103, "owner.collapse", True, False, path=[0, 0])
                    run(103, "owner.collapse", True, False, path=[0])
            finally:
                plans.release(key)
        final = sample["final"]
        self.assertTrue(final["list_style"] and final["report_style"])
        self.assertGreater(final["measure_list"], 0)
        self.assertGreater(final["measure_report"], 0)
        self.assertGreater(final["draw_list"], 0)
        self.assertEqual(final["parent_commands"], 0)
        self.assertEqual(final["tree_expansion_callbacks"], 0)
        self.assertEqual(final["list_first"], 5)
        self.assertEqual(final["selection"], 5)
        self.assertEqual(final["report_first"], report["after"])
        self.assertFalse(final["branch_open"] or final["child_open"])
        self.assertIsNone(observer.concurrency["blocked_by"])
        self.assertEqual(observer.concurrency["target_thread_changes"], 0)


if __name__ == "__main__":
    unittest.main()
