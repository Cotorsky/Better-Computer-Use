"""Local process protocol test. The substitute has no WinRT handle or external player access."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from bcu import media

_FILE=Path(media.__file__).with_name("media_worker.ps1")
_NATIVE=_FILE.read_text(encoding="ascii")
_BEFORE,_AFTER=_NATIVE.split("# BEGIN NATIVE MEDIA ADAPTER",1)
_AFTER=_AFTER.split("# END NATIVE MEDIA ADAPTER",1)[1]
_ADAPTER=r"""
function Initialize-Provider {
    $script:snapshots=0
    $script:actions=0
    $script:flags=[pscustomobject]@{IsPlayEnabled=$true;IsPauseEnabled=$true;
        IsPlayPauseToggleEnabled=$true;IsPreviousEnabled=$true;IsNextEnabled=$true}
    $script:playing=[pscustomobject]@{PlaybackStatus='Playing';Controls=$script:flags}
    $script:appId=if ($script:scenario -eq 'package') {'MockFamily_test!Player'} else {'cloudmusic.exe'}
    $script:session=[pscustomobject]@{SourceAppUserModelId=$script:appId}
    $script:session|Add-Member -MemberType ScriptMethod -Name GetPlaybackInfo -Value {return $script:playing}
    $script:other=[pscustomobject]@{SourceAppUserModelId='private-other-player.exe'}
    $script:other|Add-Member -MemberType ScriptMethod -Name GetPlaybackInfo -Value {throw 'PRIVATE'}
}
function Get-Sources($images) {
    $script:snapshots++
    if ($script:scenario -eq 'missing') {return}
    $birth=if ($script:snapshots -eq 3 -and $script:scenario -eq 'process') {100} else {99}
    $kind=if ($script:scenario -eq 'package') {'package_aumid'} else {'executable'}
    return [pscustomobject]@{Image='cloudmusic.exe';AppId=$script:appId;Kind=$kind;Pid=912;Birth=$birth}
}
function Test-SameSource($one,$two) { $one.Birth -eq $two.Birth }
function Test-SameSession($one,$two) { [object]::ReferenceEquals($one,$two) }
function Read-Commit { [Console]::In.ReadLine() }
function Open-Manager {
    $fake=[pscustomobject]@{Message='do not expose this'}
    $fake|Add-Member -MemberType ScriptMethod -Name GetSessions -Value {
        if ($script:scenario -eq 'none') {return @($script:other)}
        if ($script:scenario -eq 'duplicates') {return @($script:session,$script:session)}
        if ($script:scenario -eq 'disabled') {$script:flags.IsPauseEnabled=$false}
        if ($script:snapshots -eq 3) {
            if ($script:scenario -eq 'missingAfterPreview') {return @($script:other)}
            if ($script:scenario -eq 'secondAlias') {return @($script:session,$script:session)}
            if ($script:scenario -eq 'state') {$script:playing.PlaybackStatus='Paused'}
            if ($script:scenario -eq 'controls') {$script:flags.IsNextEnabled=$false}
            if ($script:scenario -eq 'session') {
                $new=[pscustomobject]@{SourceAppUserModelId=$script:appId}
                $new|Add-Member -MemberType ScriptMethod -Name GetPlaybackInfo -Value {return $script:playing}
                return @($new)
            }
        }
        return @($script:other,$script:session)
    }
    return $fake
}
function Send-PlayerCommand($session,$op) {
    if (-not (Test-SameSession $session $script:session)) {throw 'WRONG_SESSION'}
    $script:actions++
    if ($script:actions -gt 1) {throw 'MULTIPLE_COMMANDS'}
    if ($script:scenario -eq 'rejected') {return $false}
    if ($op -in @('pause','toggle')) {$script:playing.PlaybackStatus='Paused'}
    return $true
}
"""


def _script(mode):
    if not mode.isascii() or not mode.isalpha():
        raise ValueError
    script=_BEFORE+"\n$script:scenario='"+mode+"'\n"+_ADAPTER+_AFTER
    for forbidden in ("[Windows.Media.","TryPlayAsync(","TryPauseAsync(","RequestAsync(","GetProcessesByName("):
        if forbidden in script:
            raise AssertionError("Expected a fully synthetic adapter")
    return script


@unittest.skipUnless(os.name=="nt" and os.environ.get("BCU_TEST_MEDIA")=="1",
                     "Synthetic Windows PowerShell worker; no real media API operations")
class SyntheticWindows(unittest.TestCase):
    def _worker(self,scenario):
        with patch.object(Path,"read_text",return_value=_script(scenario)):
            worker=media._Worker()
        self.addCleanup(worker.close)
        return worker

    def _preview(self,scenario="happy",op="pause"):
        worker=self._worker(scenario)
        start=worker.exchange({"images":["cloudmusic.exe"],"op":op})
        self.assertNotIn("private",str(start))
        return worker,start

    def test_compile_only_and_check_local_identity_helpers(self):
        import win32api
        exe=Path(win32api.GetSystemDirectory())/"WindowsPowerShell/v1.0/powershell.exe"
        prefix=_NATIVE.split("function Get-Sources(",1)[0]
        self.assertNotIn("RequestAsync()",prefix)
        prefix=prefix.replace("Process.GetProcessesByName(Path.GetFileNameWithoutExtension(image))",
                              "new[]{Process.GetCurrentProcess()}")
        self.assertNotIn("Process.GetProcessesByName",prefix)
        script=prefix+"""
Initialize-Provider
$one=[Object]::new()
if (-not [BcuMedia.Match]::SameSession($one,$one)) {throw 'SAME'}
if ([BcuMedia.Match]::SameSession($one,[Object]::new())) {throw 'DIFFERENT'}
$ids=@([BcuMedia.Match]::Discover([string[]]@('powershell.exe')))
if ($ids.Count -ne 1 -or $ids[0].Pid -ne $PID -or $ids[0].Image -ne 'powershell.exe') {throw 'IDENTITY'}
if ([BcuMedia.Match]::WaitForCommit() -cne 'synthetic') {throw 'PIPE'}
[Console]::Write('OK')
"""
        r=subprocess.run([str(exe),"-NoLogo","-NoProfile","-NonInteractive","-MTA","-Command",script],
                         input=b"synthetic\n",capture_output=True,timeout=12,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual((r.returncode,r.stdout),(0,b"OK"),r.stderr[-400:])

    def test_full_frame_protocol_status_and_no_global_fallback(self):
        for mode,code in (("none","NO_EXACT_MEDIA_SOURCE"),("missing","PLAYER_NOT_RUNNING"),
                          ("duplicates","AMBIGUOUS_MEDIA_SOURCE")):
            with self.subTest(mode=mode):
                _,r=self._preview(mode,"status")
                self.assertEqual(r.get("error"),code,r)
                self.assertFalse(r["attempted"])
        _,r=self._preview("disabled","pause")
        self.assertNotIn("media.pause",media._available(r["state"],r["mask"]))
        self.assertFalse(r["attempted"])

    def test_commit_and_readback_on_exact_process_and_package(self):
        for mode,action in (("happy","pause"),("package","toggle"),("happy","next")):
            with self.subTest(mode=mode,action=action):
                worker,r=self._preview(mode,action)
                self.assertTrue(r["ok"],r)
                self.assertEqual(r["kind"],"package_aumid" if mode=="package" else "executable")
                self.assertEqual(r["mask"],31)
                self.assertEqual(r["state"],"Playing")
                end=worker.exchange({"phase":"commit"})
                self.assertTrue(end["ok"] and end["accepted"] and end["attempted"],end)
                self.assertEqual(end["state"],"Paused" if action!="next" else "Playing")

    def test_changed_transport_stops_before_send(self):
        for mode,code in (("session","UNSTABLE_SESSION_IDENTITY"),("state","PLAYER_STATE_CHANGED"),
                          ("controls","PLAYER_STATE_CHANGED"),("process","PLAYER_CHANGED"),
                          ("secondAlias","AMBIGUOUS_MEDIA_SOURCE"),("missingAfterPreview","NO_EXACT_MEDIA_SOURCE")):
            with self.subTest(mode=mode):
                worker,r=self._preview(mode)
                self.assertTrue(r["ok"],r)
                end=worker.exchange({"phase":"commit"})
                self.assertEqual(end.get("error"),code,end)
                self.assertFalse(end["attempted"])
                self.assertNotIn("private",str(end))

    def test_declined_or_unknown_phase(self):
        worker,_=self._preview("rejected")
        r=worker.exchange({"phase":"commit"})
        self.assertTrue(r["attempted"])
        self.assertEqual(r["error"],"MEDIA_REJECTED")
        worker,_=self._preview()
        r=worker.exchange({"phase":"anything-else"})
        self.assertFalse(r["attempted"])
        self.assertEqual(r["error"],"MEDIA_EXPIRED")


@unittest.skipUnless(os.name=="nt" and os.environ.get("BCU_TEST_MEDIA_READINESS")=="1",
                     "Opt-in aggregate only, no session or track properties")
class AnonymousAvailability(unittest.TestCase):
    def test_manager_count_only(self):
        prefix=_NATIVE.split("function Send-PlayerCommand(",1)[0]
        self.assertNotIn("TryPlayAsync",prefix)
        script=prefix+"""
$null=[Console]::In.ReadLine()
Initialize-Provider
$manager=Open-Manager
if ($null -eq $manager) {throw 'MISSING'}
Write-Receipt @{count=[int]@($manager.GetSessions()).Count}
"""
        self.assertNotIn("SourceAppUserModelId",script)
        with patch.object(Path,"read_text",return_value=script):
            worker=media._Worker()
        self.addCleanup(worker.close)
        report=worker.exchange({"phase":"count"})
        self.assertEqual(set(report),{"count"})
        self.assertIs(type(report["count"]),int)
        self.assertGreaterEqual(report["count"],0)


if __name__=="__main__": unittest.main()
