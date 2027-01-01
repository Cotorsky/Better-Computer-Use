import asyncio
import os
import unittest
from scripts.race_trials import race


class DualServer(unittest.TestCase):
    def test_never_accept_external_target(self):
        for n in (-1,0,16,True,"test",{}):
            with self.assertRaises(ValueError):
                asyncio.run(race(n))

    @unittest.skipUnless(os.environ.get("BCU_TEST_CLIENT_RACE")=="1","Own off-screen sample only")
    def test_two_sessions_cannot_duplicate_an_append(self):
        result=asyncio.run(asyncio.wait_for(race(3),60))
        self.assertEqual(result["unique_writes"],3)
        self.assertEqual(sum(result["conflicts"].values()),3)
        self.assertEqual(result["added_utf16_units"],12)
        self.assertEqual(result["replays_denied"],6)
