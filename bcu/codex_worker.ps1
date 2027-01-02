$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
# Fixed paths, scripts and input channel. All request data is JSON on stdin.
$req=[Console]::In.ReadToEnd()|ConvertFrom-Json
$target=[IntPtr][long]$req.hwnd
$owner=[uint32]$req.pid
$report=@{ok=$false;attempted=$false;stage='initializing'}
$native=$null
function Confirm-Owner {
    $process=[Diagnostics.Process]::GetProcessById($owner)
    if ($process.StartTime.ToFileTimeUtc().ToString() -cne $req.birth -or
        $process.MainModule.FileName -ine $req.image) {throw 'PROCESS_CHANGED'}
    [DraftGuard]::Check()
}
try {
    [DraftGuard]::Start($target,$owner,[IntPtr][long]$req.foreground,[string]$req.lane)
    Confirm-Owner
    $report.stage='connect'
    $native=[ElectronNative.CodexEditor]::new()
    if ($native.AutoFocus) {throw 'AUTO_FOCUS_UNSAFE'}
    $origin='app://-/index.html'
    $native.Open($target,[int]$owner,[string]$req.title,$origin,[string]$req.nonce)
    $report.before=[int]$native.Length
    $report.busy=[bool]$native.Busy
    $report.can_submit=[bool]$native.SendEnabled
    $report.focused=[bool]$native.Focused
    $report.selection_count=[int]$native.Selections
    $report.selection=[string]$native.SelectionState
    Confirm-Owner
    if ($req.phase -eq 'verify') {
        if ($req.operation -ne 'status') {throw 'INVALID_PHASE'}
        if ($req.pending_readback -eq $true) {
            $native.VerifyPending([string]$req.expected,[string]$req.original)
            $report.stable_pair=$true
            $report.selection=[string]$native.SelectionState
            $report.can_submit=[bool]$native.SendEnabled
            $report.busy=[bool]$native.Busy
        } else {
            $native.Verify([string]$req.expected)
        }
        $report.after=[int]$native.Length
        $report.verified=$true
    } elseif ($req.phase -in @('status','preview','apply')) {
        $native.Plan([string]$req.operation,[string]$req.text,[string]$req.find)
        if($req.phase -eq 'status') {
            $report.can_submit=[bool]$native.SendEnabled
            $report.busy=[bool]$native.Busy
            if($req.text.Length -gt 0) {$report.matches_expected=[bool]$native.Matches}
        }
        $report.requested=[int]$native.NextLength
        if ($req.phase -eq 'preview') {
            $report.identity=$native.Seal
        } elseif ($req.phase -eq 'apply') {
            Confirm-Owner
            if ($req.operation -eq 'status') {throw 'INVALID_OPERATION'}
            try {
                $native.Confirm([string]$req.expected,[uint64]$req.deadline)
                $native.Observe()
            } finally {
                $native.StopListening()
            }
            $report.text_event=[bool]$native.TextEvent
            $report.verified=[bool]$native.Verified
            $report.pending_readback=[bool]$native.PendingReadback
            if ($native.PendingReadback) {$report.original_identity=$native.OriginalSeal}
            $report.after=[int]$native.Length
            $report.post_identity=$native.PostSeal
            $report.submitted=[bool]$native.Sent
            $report.busy_after=[bool]$native.Busy
            $report.selection_after=[string]$native.SelectionState
        }
    } else {throw 'INVALID_PHASE'}
    Confirm-Owner
    $report.ok=$true
    $report.stage=if($report.pending_readback){'readback_required'}else{'verified'}
} catch {
    $err=$_.Exception.GetBaseException().Message
    $report.error=if($err -cmatch '^[A-Z_]{3,64}$'){$err}else{'COMPOSER_UNAVAILABLE'}
    if($native -and $native.Stage){$report.stage=$native.Stage}
    if($report.stage -eq 'connect' -and $report.error -eq 'COMPOSER_UNAVAILABLE'){
        $report.error='COMPOSER_CONNECTION_UNAVAILABLE'
    }
} finally {
    if($native){
        $report.attempted=[bool]$native.Attempted
        $report.auto_focus=[bool]$native.AutoFocus
        $report.discovery_reconnected=[bool]$native.Reconnected
    }
    $report.checks=[DraftGuard]::Checks
    $report.foreground_events=[DraftGuard]::ForegroundEvents
    $report.focus_events=[DraftGuard]::FocusEvents
    $report.changed_focus=[DraftGuard]::Changed
    $report.foreground=[DraftGuard]::Foreground
    [DraftGuard]::Close()
}
$out=$report|ConvertTo-Json -Compress -Depth 4
[Console]::Write($out)
