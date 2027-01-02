"""Named-player tests with synthetic workers. Never send anything to a real player."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import os
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

from bcu import media

WORKER = Path(media.__file__).with_name("media_worker.ps1")
MASK = 31


def _playing(**changes):
    return {**dict(ok=True,attempted=False,state="Playing",mask=MASK,pid=911,
                   image="cloudmusic.exe",kind="executable"),**changes}


def _done(**changes):
    return {**dict(ok=True,attempted=True,state="Paused",accepted=True),**changes}


class FakeWorker:
    def __init__(self,initial=None,after=None):
        self.inbox=[initial or _playing(),after or _done()]
        self.sent=[]
        self.closed=False

    def exchange(self,frame):
        if self.closed:
            raise AssertionError("worker already closed")
        self.sent.append(frame)
        result=self.inbox.pop(0)
        if isinstance(result,Exception):
            raise result
        return result

    def close(self):
        self.closed=True


class MediaPolicy(unittest.TestCase):
    def setUp(self):
        self.now=100
        self.pool=threading.BoundedSemaphore(4)
        self.worker=FakeWorker()
        self.players=media.MediaPlans(clock=lambda:self.now)
        for mock in (patch.object(media,"_SLOTS",self.pool),
                     patch.object(media,"_Worker",side_effect=lambda:self.worker),
                     patch.object(media,"target_lock",side_effect=lambda pid:nullcontext()),
                     patch.dict(os.environ,BCU_ALLOW_ACTIONS=",".join(sorted(media.ACTIONS)))):
            mock.start()
            self.addCleanup(mock.stop)
        self.addCleanup(self.players.close)

    def test_construction_does_not_access_player(self):
        media.MediaPlans()
        media._Worker.assert_not_called()

    def test_catalog_labels_and_bitness(self):
        self.assertEqual(media._product("网易云音乐"),("cloudmusic",("cloudmusic.exe",)))
        self.assertEqual(media._product("PotPlayerMini64.exe"),("potplayer",("potplayermini64.exe",)))
        self.assertEqual(media._product("PotPlayerMini64"),("potplayer",("potplayermini64.exe",)))
        self.assertEqual(set(media._product("PotPlayer")[1]),{"potplayermini.exe","potplayermini64.exe"})
        self.assertEqual(media._product("腾讯视频")[0],"qqlive")
        self.assertEqual(media._product("哔哩哔哩")[0],"bilibili")

    def test_unsupported_targets_and_actions_never_launch_worker(self):
        for name in ("all","unknown","browser","C:/cloudmusic.exe","PotPlayer*","?",None,[],True,
                     "网易云音乐\n","cloudmusic --help","QQ","cloudmusic-extra.exe"):
            self.assertFalse(self.players.status(name)["ok"])
        for action in ("media.stop","media.pause;","play","volume.set",{},True,None):
            self.assertFalse(self.players.preview("网易云音乐",action)["ok"])
        media._Worker.assert_not_called()

    def test_no_launch_without_grant(self):
        with patch.dict(os.environ,BCU_ALLOW_ACTIONS="*"):
            r=self.players.preview("cloudmusic","media.pause")
            self.assertFalse(r["enabled"])
            self.assertNotIn("plan",r)
            media._Worker.assert_not_called()

    def test_only_correct_state_and_mask_actions(self):
        for state in ("Closed","Opened","Changing"):
            self.assertEqual(media._available(state,31),[])
        self.assertEqual(media._available("Stopped",31),["media.play"])
        self.assertEqual(media._available("Paused",3),["media.play"])
        self.assertEqual(media._available("Playing",3),["media.pause"])
        self.assertEqual(media._available("Playing",24),["media.next","media.previous"])
        self.assertEqual(media._available("Playing",0),[])

    def test_status_redaction_and_permission_intersection(self):
        self.worker=FakeWorker(_playing(title="private",path="private",apps=["private"],kind="package_aumid"))
        with patch.dict(os.environ,BCU_ALLOW_ACTIONS="media.pause"):
            r=self.players.status("cloudmusic")
        self.assertTrue(r["read_only"] and r["available"])
        self.assertEqual(r["state"],"Playing")
        self.assertEqual(r["matched_by"],"package_aumid")
        self.assertIn("media.next",r["available_actions"])
        self.assertEqual(r["permitted_actions"],["media.pause"])
        self.assertFalse(r["global_fallback"])
        self.assertNotIn("plan",r)
        self.assertNotIn("private",str(r))
        self.assertNotIn("pid",r)
        self.assertTrue(self.worker.closed)

    def test_wrong_image_or_untrusted_state(self):
        for changes in ({"image":"unknown.exe"},{"mask":32},{"mask":True},{"pid":0},
                        {"kind":"private"},{"state":"private"},{"attempted":True}):
            self.worker=FakeWorker(_playing(**changes))
            result=self.players.preview("网易云音乐","media.pause")
            self.assertFalse(result["ok"])
            self.assertNotIn("plan",result)
            self.assertTrue(self.worker.closed)
            self.assertNotIn("private",str(result))

    def test_no_player_or_duplicate_has_no_fallback(self):
        for reason in media._MISSING:
            self.worker=FakeWorker(dict(ok=False,attempted=False,error=reason))
            r=self.players.preview("cloudmusic","media.pause")
            self.assertFalse(r["global_fallback"])
            self.assertFalse(r["available"])
            self.assertEqual(r["reason"],reason)
            self.assertNotIn("plan",r)
            self.assertTrue(self.worker.closed)

    def test_disabled_control_no_submission(self):
        for info in (_playing(mask=0),_playing(state="Changing"),_playing(state="Paused")):
            self.worker=FakeWorker(info)
            r=self.players.preview("cloudmusic","media.pause")
            self.assertEqual(r["reason"],"MEDIA_CONTROL_UNAVAILABLE")
            self.assertNotIn("plan",r)
            self.assertEqual(len(self.worker.sent),1)
            self.assertTrue(self.worker.closed)

    def test_one_prepared_player_commit_at_most_once(self):
        preview=self.players.preview("网易云音乐","media.pause")
        token=preview["plan"]
        self.assertTrue(token.startswith("player."))
        self.assertEqual(preview["expires_in"],60)
        self.assertEqual(len(self.worker.sent),1)
        self.assertFalse(self.worker.closed)
        with ThreadPoolExecutor(5) as t:
            outputs=list(t.map(self.players.apply,[token]*15))
        ok=[r for r in outputs if r["ok"]]
        self.assertEqual(len(ok),1)
        self.assertTrue(ok[0]["verified"])
        self.assertEqual(ok[0]["state"],"Paused")
        self.assertFalse(ok[0]["outcome_unknown"])
        self.assertEqual(self.worker.sent[-1],{"phase":"commit"})
        self.assertEqual(len(self.worker.sent),2)
        self.assertTrue(self.worker.closed)

    def test_stale_state_consumes_plan_without_action(self):
        self.worker=FakeWorker(after=dict(ok=False,error="PLAYER_STATE_CHANGED",attempted=False))
        token=self.players.preview("cloudmusic","media.pause")["plan"]
        r=self.players.apply(token)
        self.assertFalse(r["outcome_unknown"] or r["attempted"])
        self.assertEqual(r["error"],"PLAYER_STATE_CHANGED")
        self.assertFalse(self.players.apply(token)["ok"])

    def test_acceptance_alone_is_not_verified_track_or_playback(self):
        for op in ("next","previous"):
            self.worker=FakeWorker()
            token=self.players.preview("cloudmusic","media."+op)["plan"]
            r=self.players.apply(token)
            self.assertTrue(r["accepted"] and r["outcome_unknown"])
            self.assertFalse(r["verified"])
        self.worker=FakeWorker(after=_done(state="Playing"))
        r=self.players.apply(self.players.preview("cloudmusic","media.pause")["plan"])
        self.assertEqual(r["error"],"PLAYBACK_NOT_VERIFIED")
        self.assertTrue(r["outcome_unknown"])

    def test_timeout_or_corrupt_response_never_replays(self):
        for bad in (TimeoutError("private"),{"ok":True,"state":"private"},_done(accepted=False),[False]):
            self.worker=FakeWorker(after=bad)
            token=self.players.preview("网易云音乐","media.toggle")["plan"]
            r=self.players.apply(token)
            self.assertFalse(r["ok"])
            self.assertTrue(r["outcome_unknown"])
            self.assertNotIn("private",str(r))
            self.assertFalse(self.players.apply(token)["ok"])
            self.assertEqual(len(self.worker.sent),2)

    def test_revoke_and_expire_do_not_submit(self):
        for mode in ("revoke","deadline","timer","close"):
            with self.subTest(phase=mode):
                self.worker=FakeWorker()
                token=self.players.preview("cloudmusic","media.pause")["plan"]
                if mode=="deadline": self.now+=60
                if mode=="timer": self.players._expire(token)
                if mode=="close": self.players.close()
                with patch.dict(os.environ,BCU_ALLOW_ACTIONS="" if mode=="revoke" else "media.pause"):
                    self.assertFalse(self.players.apply(token)["ok"])
                self.assertEqual(len(self.worker.sent),1)
                self.assertTrue(self.worker.closed)

    def test_target_lock_refusal_discards_without_submission(self):
        token=self.players.preview("cloudmusic","media.pause")["plan"]
        media.target_lock.side_effect=media.TargetLockError("TARGET_BUSY")
        result=self.players.apply(token)
        self.assertEqual(result["error"],"TARGET_BUSY")
        self.assertFalse(result["outcome_unknown"])
        self.assertTrue(self.worker.closed)
        self.assertEqual(len(self.worker.sent),1)

    def test_lease_limit_and_recovery(self):
        roots=[]
        for p in ("cloudmusic","qqlive","bilibili","spotify"):
            self.worker=FakeWorker(_playing(image=media._product(p)[1][0]))
            roots.append(self.worker)
            self.assertIn("plan",self.players.preview(p,"media.pause"))
        self.assertEqual(self.players.status("cloudmusic")["error"],"MEDIA_BUSY")
        self.players.close()
        self.assertTrue(all(r.closed for r in roots))
        self.worker=FakeWorker()
        self.assertTrue(self.players.status("cloudmusic")["ok"])

    def test_overlapping_preview_does_not_replace_first_command(self):
        first=self.worker
        token=self.players.preview("网易云音乐","media.pause")["plan"]
        self.worker=FakeWorker()
        other=self.players.preview("CloudMusic.exe","media.toggle")
        self.assertEqual(other["error"],"PLAYER_PREVIEW_PENDING")
        self.assertNotIn("plan",other)
        self.assertTrue(self.worker.closed)
        self.assertTrue(self.players.apply(token)["ok"])
        self.assertTrue(first.closed)
        self.assertEqual(len(first.sent),2)

    def test_malformed_or_abnormal_preview_returns_no_private_data(self):
        for initial in (ValueError("private"),dict(ok=False,error="PRIVATE"),
                        dict(ok=False,error="private",attempted=False)):
            self.worker=FakeWorker(initial)
            report=self.players.preview("网易云音乐","media.pause")
            self.assertFalse(report["ok"])
            self.assertNotIn("plan",report)
            self.assertNotIn("private",str(report).lower())
            self.assertTrue(self.worker.closed)

    def test_source_has_no_track_or_current_session_queries(self):
        script=WORKER.read_text(encoding="ascii")
        for forbidden in ("GetCurrentSession(","TryGetMediaPropertiesAsync(","GetTimelineProperties(",
                          "SendInput(","GetWindowText(","SetForegroundWindow(","ReadToEnd("):
            self.assertNotIn(forbidden,script)
        self.assertLess(len(script),30000)


if __name__=="__main__": unittest.main()
