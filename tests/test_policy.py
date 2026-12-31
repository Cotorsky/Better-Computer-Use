import os
import unittest
from unittest.mock import patch, Mock
from concurrent.futures import ThreadPoolExecutor
from bcu.policy import Plans, READS, WRITES
from bcu.system import ACTIONS, READ_ONLY, system_action


class PolicyTests(unittest.TestCase):
    def setUp(self):
        scope = patch.dict(os.environ, {"BCU_ALLOW_ACTIONS": "volume.set"})
        scope.start()
        self.addCleanup(scope.stop)
        self.native = Mock(return_value={"ok": True})
        self.now = 0
        self.p = Plans(self.native, lambda: self.now)

    def test_inventory(self):
        self.assertEqual(READS, READ_ONLY)
        self.assertEqual(WRITES, ACTIONS.keys() - READ_ONLY)

    def test_default_deny(self):
        for value in ("", "*", "volume", "volume.get"):
            os.environ["BCU_ALLOW_ACTIONS"] = value
            self.assertNotIn("plan", self.p.preview("volume.set", {"percent": 0}))
        self.assertFalse(self.p.preview("volume.get", {})["ok"])
        self.assertTrue(all(c.kwargs["apply"] is False for c in self.native.call_args_list))

    def test_validation(self):
        p = Plans(system_action)
        self.assertNotIn("plan", p.preview("volume.set", {"percent": True}))
        self.assertNotIn("plan", p.preview("volume.set", {"percent": 101}))

    def test_expiry_and_revocation(self):
        key = self.p.preview("volume.set", {"percent": 5})["plan"]
        self.now = 60
        self.assertFalse(self.p.apply(key)["ok"])
        key = self.p.preview("volume.set", {"percent": 5})["plan"]
        os.environ["BCU_ALLOW_ACTIONS"] = ""
        self.assertFalse(self.p.apply(key)["ok"])

    def test_concurrent_apply_immutable(self):
        params = {"percent": 10}
        preview = self.p.preview("volume.set", params)
        params["percent"] = 100
        preview["params"]["percent"] = 70
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(self.p.apply, [preview["plan"]] * 8))
        self.assertEqual(sum(r["ok"] for r in results), 1)
        self.native.assert_called_with("volume.set", {"percent": 10}, apply=True)
        self.assertEqual(self.native.call_count, 2)
