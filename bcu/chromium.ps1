# Uses the same strict input-desktop monitor as the stock Electron adapter.
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
$report = @{ok=$false; attempted=$false}
$owner = [uint32]$request.pid
$target = [IntPtr][long]$request.hwnd
function Confirm-PackagedWindow {
    if (-not [ElectronGuard]::Check()) { throw 'FOCUS_GUARD' }
    $process = [Diagnostics.Process]::GetProcessById($owner)
    if ([string]$process.StartTime.ToFileTimeUtc() -cne $request.birth -or
        $process.MainModule.FileName -ine $request.executable) { throw 'BAD_TARGET' }
}
function Read-PackagedState([bool]$verifyOnly) {
    $session.Prepare($target,$owner,$request.document,$request.action,[string]$request.automation_id,
                     $request.role,$request.selector,[string]$request.parent_id,[string]$request.panel_id,
                     [string]$request.caption,[string]$request.text,[int]$request.number,$verifyOnly)
}
try {
    [ElectronGuard]::Start($target,$owner)
    Confirm-PackagedWindow
    $session = [ElectronNative.PackagedSession]::new()
    $report.auto_focus = $session.AutoFocus
    if ($report.auto_focus) { throw 'AUTO_FOCUS_UNSAFE' }
    if ($request.phase -eq 'inspect') {
        $report.nodes = @($session.Inspect($target,$owner,[int]$request.limit))
        $report.truncated = $session.Truncated
        $report.documents = $session.Documents
    } elseif ($request.phase -eq 'verify') {
        Read-PackagedState $true
        if ($session.Identity -cne $request.identity) { throw 'READBACK_MISMATCH' }
        $report.after = $session.Before
    } elseif ($request.phase -in @('preview','apply')) {
        Read-PackagedState $false
        Confirm-PackagedWindow
        $report.before = $session.Before
        if ($request.phase -eq 'preview') {
            $report.identity = $session.Identity
        } else {
            if ($session.Identity -cne $request.identity) { throw 'PREVIEW_STALE' }
            Read-PackagedState $false
            if ($session.Identity -cne $request.identity) { throw 'PREVIEW_STALE' }
            Confirm-PackagedWindow
            $report.attempted = $true
            $session.Commit($request.identity)
            for ($i=0; $i -lt 20; $i++) {
                Start-Sleep -Milliseconds 25
                Confirm-PackagedWindow
                if (-not $session.StillUnfocused()) { throw 'FOCUS_GUARD' }
            }
            $session.Verify()
            $report.after = $session.After
            $report.post_identity = $session.PostIdentity
        }
    } else { throw 'BAD_OPERATION' }
    Confirm-PackagedWindow
    $report.ok = $true
} catch {
    $errorCode = $_.Exception.GetBaseException().Message
    $report.error = if ($errorCode -cmatch '^[A-Z_]{3,48}$') { $errorCode } else { 'PROVIDER_REFUSED' }
} finally {
    $report.initially_active = [ElectronGuard]::InitiallyActive
    $report.activation_changed = [ElectronGuard]::ActiveChanged
    $report.keyboard_focus_changed = [ElectronGuard]::FocusChanged
    $report.focus_events = [ElectronGuard]::FocusEvents
    $report.foreground_events = [ElectronGuard]::ForegroundEvents
    $report.checks = [ElectronGuard]::Checks
    [ElectronGuard]::Stop()
}
[Console]::Write(($report | ConvertTo-Json -Depth 6 -Compress))
