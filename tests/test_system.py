"""Tests never issue real mutations, even when run on Windows."""
import unittest
from unittest.mock import patch
import subprocess

from bcu import system, system_win

GUID = "00000000-0000-0000-0000-000000000000"


class SettingsTests(unittest.TestCase):
    @patch("bcu.system._run_native", side_effect=AssertionError("unexpected API call"))
    def test_all_writes_default_to_preview(self, worker):
        actions = {
            "volume.set": {"percent": 0}, "volume.mute": {"muted": False},
            "audio.set": {"session": "audio:" + "b" * 32, "percent": 37},
            "audio.mute": {"session": "audio:" + "b" * 32, "muted": True},
            "brightness.set": {"monitor": "ddc:" + "a" * 24, "percent": 100},
            "wifi.connect": {"interface": GUID, "profile": "WiFi 中文 ; $(echo)"},
            "input.set": {"hwnd": 101, "pid": 102, "layout": "00000409"},
            **{"media." + action: {} for action in
               ("play", "pause", "toggle", "next", "previous")},
        }
        discovery = system.system_action("capabilities", {})
        self.assertEqual(set(actions), set(discovery["actions"]) - set(discovery["read_only"]))
        for action, params in actions.items():
            with self.subTest(action=action):
                result = system.system_action(action, params)
                self.assertTrue(result["ok"])
                self.assertEqual(result["mode"], "preview")
        worker.assert_not_called()

    @patch("bcu.system._run_native", side_effect=AssertionError("unexpected API call"))
    def test_invalid_requests(self, worker):
        for action, params in [
            ("volume.increase", {}), ("media.previous", {"app": "\0"}),
            ("wifi.list", {"password": "x"}), ("media.status", {"app": ""}),
            ("input.set", {"hwnd": 10, "pid": 4, "layout": "BAD"}),
            ("input.set", {"hwnd": 0, "pid": 1, "layout": "00000409"}),
            ("wifi.connect", {"interface": "invalid", "profile": "a"}),
            ("wifi.connect", {"interface": GUID, "profile": "d" * 256}),
            ("brightness.set", {"monitor": "*", "percent": 50}),
            ("audio.set", {"session": "example.exe", "percent": 50}),
            ("audio.mute", {"pid": 101, "muted": True}),
            ("audio.sessions", {"app": "example.exe"}),
        ]:
            with self.subTest(action=action):
                result = system.system_action(action, params, True)
                self.assertEqual(result["error"], "invalid_arguments")
        for value in (-1, 0.5, True, None, 101, "30"):
            self.assertFalse(system.system_action("volume.set", {"percent": value}, True)["ok"])
        for value in (None, 1, "true", [], {}):
            self.assertFalse(system.system_action("media.play", {}, value)["ok"])
        worker.assert_not_called()

    @patch("bcu.system._run_native", side_effect=AssertionError("unexpected API call"))
    def test_wifi_requires_disconnect_acknowledgement(self, worker):
        result = system.system_action("wifi.connect", {
            "interface": GUID, "profile": "example"
        }, True)
        self.assertEqual(result["error"], "disconnect_risk")
        worker.assert_not_called()

    @patch("bcu.system._run_native", return_value={"ok": True, "verified": True})
    def test_apply_routes_once(self, worker):
        with patch.object(system.os, "name", "nt"):
            result = system.system_action("volume.set", {"percent": 20}, True)
        self.assertEqual(result["mode"], "apply")
        worker.assert_called_once_with("volume.set", {"percent": 20})

    @patch("bcu.system._run_native", side_effect=subprocess.TimeoutExpired("worker", 10))
    def test_timeout_does_not_retry_toggle(self, worker):
        with patch.object(system.os, "name", "nt"):
            result = system.system_action("media.toggle", {}, True)
        self.assertFalse(result["ok"])
        self.assertTrue(result["outcome_unknown"])
        worker.assert_called_once()

    def test_stale_monitor(self):
        with patch.object(system_win, "_ps", return_value=[]) as ps:
            with self.assertRaisesRegex(system_win.NativeError, "Refresh"):
                system_win._wmi_screens({"monitor": "wmi:" + "a" * 24, "percent": 10})
        ps.assert_called_once()

    def test_brightness_verification_mismatch(self):
        screen = {"instance": "dummy", "percent": 50, "levels": [10, 50, 90]}
        key = system_win._monitor_id("wmi", "dummy")
        with patch.object(system_win, "_ps", return_value=[screen]) as ps:
            result = system_win._wmi_screens({"monitor": key, "percent": 10})
        self.assertEqual(ps.call_count, 2)
        self.assertFalse(result["verified"])
        self.assertTrue(result["outcome_unknown"])

    def test_vcp_luminance_bounds_and_type(self):
        def sample(kind, value, maximum):
            def fake(handle, code, returned_kind, current, upper):
                self.assertEqual(code, 0x10)
                returned_kind._obj.value = kind
                current._obj.value = value
                upper._obj.value = maximum
                return True
            return system_win._read_ddc(1, None, fake, "vcp")[0]
        self.assertEqual(sample(1, 25, 255), (0, 25, 255))
        self.assertIsNone(sample(0, 25, 100))
        self.assertIsNone(sample(1, 0, 0))
        self.assertIsNone(sample(1, 101, 100))

    def test_missing_hardware_is_not_a_writable_endpoint(self):
        with patch.object(system_win, "_ps", return_value={"error": "7"}), \
                patch.object(system_win, "_ddc_screens", return_value=[]):
            result = system_win.brightness("list", {})
        self.assertEqual(result["monitors"], [])
        self.assertEqual(result["unavailable"]["wmi"], "wmi_not_supported")

    @patch("bcu.system_win._ps")
    def test_media_source_is_data(self, ps):
        value = "player' $(echo hello)"
        system_win.media("pause", {"app": value})
        script, values = ps.call_args.args
        self.assertNotIn(value, script)
        self.assertEqual(values, {"op": "pause", "app": value})


class AudioSessionTests(unittest.TestCase):
    def setUp(self):
        self.master, self.other, self.target = object(), object(), object()
        self.values = {
            self.master: {"percent": 60, "muted": True},
            self.target: {"percent": 30, "muted": True},
            self.other: {"percent": 40, "muted": False},
        }
        self.rows = [
            ({"session": "target", "app": "same.exe", "writable": True}, self.target),
            ({"session": "other", "app": "same.exe", "writable": True}, self.other),
        ]

    def read(self, obj, *, endpoint=False):
        self.assertEqual(endpoint, obj is self.master)
        return self.values[obj].copy()

    def adjust(self, op, write, **params):
        with patch.object(system_win, "_levels", side_effect=self.read), \
                patch.object(system_win, "_write_session", side_effect=write) as setter:
            result = system_win._adjust_session(op, params, self.rows, self.master)
        return result, setter

    def test_identity_binds_both_device_and_instance(self):
        first = system_win._session_key("headphones", "private/full/path")
        self.assertNotIn("private", first)
        self.assertNotEqual(first, system_win._session_key("speakers", "private/full/path"))
        self.assertNotEqual(first, system_win._session_key("headphones", "new/instance"))

    def test_only_the_selected_session_changes(self):
        def set_value(target, op, params):
            self.values[target]["percent"] = params["percent"]

        result, setter = self.adjust("set", set_value, session="target", percent=15)
        setter.assert_called_once_with(self.target, "set", {"session": "target", "percent": 15})
        self.assertTrue(result["verified"])
        self.assertTrue(result["muted"])
        self.assertTrue(result["endpoint_unchanged"])
        self.assertTrue(result["other_sessions_unchanged"])
        self.assertEqual(result["checked_other_sessions"], 1)

    def test_mute_keeps_session_volume(self):
        def set_mute(target, op, params):
            self.values[target]["muted"] = params["muted"]

        result, setter = self.adjust("mute", set_mute, session="other", muted=True)
        self.assertTrue(result["verified"])
        self.assertEqual(result["percent"], 40)
        self.assertTrue(result["muted"])
        setter.assert_called_once()
        result, setter = self.adjust("mute", set_mute, session="other", muted=True)
        setter.assert_not_called()

    def test_missing_duplicated_or_protected_target_is_never_written(self):
        def forbidden(*args):
            self.fail("Unexpected mutation.")

        with self.assertRaisesRegex(system_win.NativeError, "Refresh"):
            self.adjust("mute", forbidden, session="stale", muted=True)
        self.rows[0][0]["writable"] = False
        with self.assertRaisesRegex(system_win.NativeError, "read-only"):
            self.adjust("mute", forbidden, session="target", muted=False)
        self.rows.append(self.rows[1])
        with self.assertRaisesRegex(system_win.NativeError, "Refresh"):
            self.adjust("mute", forbidden, session="other", muted=True)

    def test_drift_is_reported_without_a_second_write(self):
        def drift(target, op, params):
            self.values[target]["percent"] = 20
            self.values[self.master]["muted"] = False
            self.values[self.other]["percent"] = 80

        result, setter = self.adjust("set", drift, session="target", percent=20)
        self.assertFalse(result["verified"])
        self.assertFalse(result["endpoint_unchanged"])
        self.assertFalse(result["other_sessions_unchanged"])
        self.assertTrue(result["outcome_unknown"])
        setter.assert_called_once()


if __name__ == "__main__":
    unittest.main()
