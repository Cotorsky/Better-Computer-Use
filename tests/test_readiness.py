"""A successful readiness query must never imply authorization or a verified write."""

import ctypes as ct
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from bcu import readiness as rd


class ReadinessTests(unittest.TestCase):
    def assert_private(self, data):
        self.assertTrue(data["read_only"])
        self.assertFalse(data["write_verified"])
        self.assertFalse(data["authorization_checked"])
        self.assertNotIn("private", json.dumps(data))

    def test_unsupported_requests_cannot_dispatch(self):
        with patch.object(rd, "_probe") as probe:
            for value in (None, "brightness.set", "network", "input.set", ["input"]):
                self.assertFalse(rd.readiness(value)["ok"])
            probe.assert_not_called()

    def test_display_backends_and_failure_details_are_sanitized(self):
        report = rd._brightness({
            "ok": True,
            "monitors": [{"method": name, "monitor": "private", "description": "private"}
                         for name in ("WMI", "DDC/CI", "DDC/CI VCP 0x10")],
            "unavailable": {},
            "display_diagnostics": [{"display": "private", "ddc": "private: not supported",
                                     "vcp": "private: access denied"}],
        })
        self.assert_private(report)
        self.assertEqual(report["state"], "limited")
        self.assertEqual(report["counts"]["endpoints"], 3)
        self.assertEqual(report["candidate_actions"], ["brightness.set"])
        self.assertEqual(report["reasons"], ["DDC_UNSUPPORTED", "VCP_DENIED"])

    def test_display_unavailable_is_distinct_from_zero_endpoints(self):
        data = {"ok": True, "monitors": [], "unavailable": {"wmi": "wmi_not_supported"}}
        self.assertEqual(rd._brightness(data)["state"], "blocked")
        data["unavailable"]["ddc"] = "private"
        result = rd._brightness(data)
        self.assert_private(result)
        self.assertEqual(result["state"], "unknown")
        self.assertEqual(result["candidate_actions"], [])

    def test_input_mode_and_unique_loaded_layouts(self):
        data = {"ok": True, "per_app": False, "layouts": ["04090409", "08040804", "08040804"],
                "foreground": {"layout": "private", "pid": 456, "hwnd": 1111}}
        report = rd._input(data)
        self.assert_private(report)
        self.assertEqual(report["reasons"], ["PER_APP_SWITCHING_DISABLED"])
        self.assertEqual(report["counts"]["layouts"], 2)
        self.assertNotIn("04090409", str(report))
        data["per_app"] = True
        self.assertEqual(rd._input(data)["candidate_actions"], ["input.set"])
        data["layouts"] = ["04090409"]
        self.assertEqual(rd._input(data)["reasons"], ["NO_ALTERNATE_LAYOUT"])

    def test_no_media_content_or_player_name_is_requested(self):
        for forbidden in ("SourceAppUserModelId", "MediaProperties", "TryPlay", "TryPause",
                          "TrySkip", "TryToggle", "Thumbnail", "Title"):
            self.assertNotIn(forbidden, rd._MEDIA_READ)
        report = rd._media({"sessions": 3, "current": True, "status": "Playing",
                            "pause": True, "next": True, "metadata": "private"})
        self.assert_private(report)
        self.assertEqual(report["candidate_actions"], ["media.pause", "media.next"])
        self.assertEqual(report["state"], "limited")

    def test_media_rejects_unavailable_or_unstable_current_session(self):
        for count, current, state, reason in (
            (0, False, None, "NO_MEDIA_SESSION"),
            (1, False, None, "NO_CURRENT_SESSION"),
            (1, True, "Changing", "SESSION_NOT_STABLE"),
            (1, True, "private", "PLAYBACK_INFO_UNAVAILABLE"),
        ):
            report = rd._media({"sessions": count, "current": current, "status": state,
                                "play": True, "toggle": True})
            self.assertEqual(report["candidate_actions"], [])
            self.assertEqual(report["reasons"], [reason])
            self.assert_private(report)

    def test_radio_requires_both_hardware_and_software_on(self):
        for software, hardware, expected in ((1, 1, True), (1, 2, False), (0, 1, None)):
            data = (ct.c_uint32 * 4)(1, 0, software, hardware)
            self.assertIs(rd._radio(ct.addressof(data), ct.sizeof(data)), expected)
            self.assertIsNone(rd._radio(ct.addressof(data), 12))

    def test_wifi_requires_stable_adapter_and_profile_on_same_adapter(self):
        data = {"rows": [{"state": 4, "profiles": 0, "radio": True},
                         {"state": 4, "profiles": 3, "radio": False, "name": "private"}]}
        result = rd._wifi(data)
        self.assert_private(result)
        self.assertEqual(result["candidate_actions"], [])
        data["rows"][1]["radio"] = True
        ready = rd._wifi(data)
        self.assertEqual(ready["candidate_actions"], ["wifi.connect"])
        self.assertEqual(ready["counts"]["ready_adapters"], 1)
        self.assertTrue(ready["requires_disconnect_acknowledgement"])
        data["rows"][1]["state"] = 5
        self.assertEqual(rd._wifi(data)["candidate_actions"], [])

    def test_wifi_does_not_assume_missing_permission_means_no_profiles(self):
        report = rd._wifi({"rows": [{"state": 1, "profiles": None, "radio": True, "denied": True}]})
        self.assertEqual(report["state"], "unknown")
        self.assertIn("PROFILE_COUNT_UNKNOWN", report["reasons"])
        self.assertEqual(rd._wifi({"error": 1062})["reasons"], ["WLAN_SERVICE_STOPPED"])
        self.assertEqual(rd._wifi({"rows": []})["state"], "blocked")

    def test_wifi_native_call_set_never_decodes_names_or_uses_scan(self):
        win = rd.win
        offset = 2 * ct.sizeof(win.UINT)
        interfaces = ct.create_string_buffer(offset + ct.sizeof(win._Interface))
        win.UINT.from_buffer(interfaces).value = 1
        adapter = win._Interface.from_buffer(interfaces, offset)
        adapter.state, adapter.name = 4, "private"
        profiles = (win.UINT * 2)(3, 0)  # Only a header. There are no entries to decode.
        radio = (ct.c_uint32 * 4)(1, 0, 1, 1)
        calls = []

        def bind(_api, name, *_args):
            def invoke(*args):
                calls.append(name)
                if name == "WlanOpenHandle":
                    args[-1]._obj.value = 1
                elif name == "WlanEnumInterfaces":
                    args[-1]._obj.value = ct.addressof(interfaces)
                elif name == "WlanGetProfileList":
                    args[-1]._obj.value = ct.addressof(profiles)
                elif name == "WlanQueryInterface":
                    self.assertEqual(args[2], 4)
                    args[-3]._obj.value = ct.sizeof(radio)
                    args[-2]._obj.value = ct.addressof(radio)
                elif name not in {"WlanCloseHandle", "WlanFreeMemory"}:
                    self.fail("Unexpected WLAN call")
                return 0
            return invoke

        with patch.object(ct, "WinDLL", create=True), patch.object(win, "bind", side_effect=bind):
            raw = rd._wifi_counts()
        self.assertNotIn("private", str(raw))
        self.assertEqual(raw["rows"][0]["profiles"], 3)
        self.assertEqual(calls.count("WlanFreeMemory"), 3)
        self.assertEqual(calls[-1], "WlanCloseHandle")

    def test_all_runs_only_fixed_read_operations(self):
        values = {"brightness.list": {"ok": True, "monitors": []},
                  "input.list": {"ok": True, "per_app": False, "layouts": []}}
        read = Mock(side_effect=lambda action, params: values[action])
        with (patch.object(sys, "platform", "win32"),
              patch.object(rd, "system_action", read),
              patch.object(rd.win, "_ps", return_value={"sessions": 0, "current": False}) as ps,
              patch.object(subprocess, "run", return_value=Mock(stdout=b'{"rows":[]}')) as run):
            result = rd.readiness("all")
        self.assertTrue(result["ok"])
        self.assertEqual(set(result["features"]), set(rd.FEATURES))
        self.assertEqual([c.args for c in read.call_args_list], [("brightness.list", {}), ("input.list", {})])
        self.assertEqual(run.call_args.args[0][-1], "--wifi-counts")
        ps.assert_called_once_with(rd._MEDIA_READ, {})
        self.assert_private(result)

    def test_failures_drop_provider_message(self):
        with patch.object(sys, "platform", "win32"), patch.object(
                rd.win, "_ps", side_effect=RuntimeError("private media title")):
            result = rd.readiness("media")
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "unknown")
        self.assert_private(result)


@unittest.skipUnless(sys.platform == "win32" and os.getenv("BCU_TEST_READINESS") == "1",
                     "Opt in to the anonymous read-only Windows checks.")
class ReadinessIntegration(unittest.TestCase):
    def test_windows_metadata_only(self):
        result = rd.readiness("all")
        self.assertEqual(set(result["features"]), set(rd.FEATURES))
        for row in result["features"].values():
            self.assertIn(row["state"], {"available", "limited", "unknown", "blocked"})
            self.assertTrue(row["read_only"])
            self.assertFalse(row["write_verified"] or row["authorization_checked"])
            self.assertTrue(all(type(value) is int for value in row["counts"].values()))
            self.assertNotIn("message", row)
        self.assertTrue(any(row["ok"] for row in result["features"].values()))
