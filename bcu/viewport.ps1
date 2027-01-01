# A fresh native COM worker. No UIA Invoke, edit, toggle or selection interfaces.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$lab = -not [string]::IsNullOrEmpty($env:VIEWPORT_LAB_DESKTOP)
$req = if ($lab) { [IO.File]::ReadAllText($env:VIEWPORT_LAB_REQUEST) | ConvertFrom-Json }
       else { [Console]::In.ReadToEnd() | ConvertFrom-Json }
$target=[IntPtr][long]$req.hwnd
$owner=[uint32]$req.pid
$report=@{ok=$false;attempted=$false}
function Confirm-Target {
    if (-not [ViewportGuard]::Check()) { throw 'FOCUS_GUARD' }
    $process=[Diagnostics.Process]::GetProcessById($owner)
    if ([string]$process.StartTime.ToFileTimeUtc() -cne $req.birth -or
        $process.MainModule.FileName -ine $req.executable) { throw 'PROCESS_CHANGED' }
}
function Get-Position([bool]$verifyOnly) {
    $native.Prepare($target,$owner,$req.framework,$req.role,$req.selector,[int]$req.lines,$verifyOnly)
}
try {
    [ViewportGuard]::Start($target,$owner,[string]$env:VIEWPORT_LAB_DESKTOP,[IntPtr][long]$req.start_foreground)
    Confirm-Target
    $native=[BcuViewport.ClientSession]::new()
    $report.auto_focus=$native.AutoFocus
    if ($report.auto_focus) { throw 'AUTO_FOCUS_UNSAFE' }
    if ($req.phase -eq 'inspect') {
        $report.nodes=@($native.Inspect($target,$owner,$req.framework,[int]$req.limit))
        $report.truncated=$native.Truncated
        $report.providers=$native.Providers
        $report.skipped=$native.Skipped
    } elseif ($req.phase -eq 'verify') {
        Get-Position $true
        if ($native.Identity -cne $req.identity) { throw 'READBACK_MISMATCH' }
        $report.after=$native.Before
    } elseif ($req.phase -in @('preview','apply')) {
        Get-Position $false
        $report.before=$native.Before
        if ($req.phase -eq 'preview') {
            $report.identity=$native.Identity
        } else {
            if ($native.Identity -cne $req.identity) { throw 'PREVIEW_STALE' }
            if ((Get-FileHash -LiteralPath $req.executable -Algorithm SHA256).Hash -ine $req.exe_sha256) {
                throw 'EXECUTABLE_CHANGED'
            }
            if ((Get-FileHash -LiteralPath $env:BCU_VIEWPORT_RULES -Algorithm SHA256).Hash -ine $req.policy) {
                throw 'RULES_CHANGED'
            }
            Get-Position $false
            if ($native.Identity -cne $req.identity) { throw 'PREVIEW_STALE' }
            Confirm-Target
            $report.attempted=$true
            $native.Commit($req.identity)
            for($i=0;$i -lt 24;$i++) {
                Start-Sleep -Milliseconds 25
                Confirm-Target
                if (-not $native.Unfocused()) { throw 'FOCUSED_ELEMENT' }
            }
            $native.Verify()
            $report.after=$native.After
            $report.post_identity=$native.PostIdentity
        }
    } else { throw 'BAD_OPERATION' }
    Confirm-Target
    $report.document_marker=$native.DocumentMarker
    $report.ok=$true
} catch {
    $code=$_.Exception.GetBaseException().Message
    $report.error=if($code -cmatch '^[A-Z_]{3,48}$') {$code} else {'PROVIDER_REFUSED'}
    if ($native) { $report.stage=$native.Stage }
    if ($lab -and $native) { $report.focus_scope=$native.FocusScope }
} finally {
    $report.initially_active=[ViewportGuard]::InitiallyActive
    $report.activation_changed=[ViewportGuard]::ActiveChanged
    $report.foreground_changed=[ViewportGuard]::ForegroundChanged
    $report.keyboard_focus_changed=[ViewportGuard]::FocusChanged
    $report.focus_events=[ViewportGuard]::FocusEvents
    $report.foreground_events=[ViewportGuard]::ForegroundEvents
    $report.checks=[ViewportGuard]::Checks
    [ViewportGuard]::Stop()
}
$out=$report | ConvertTo-Json -Depth 5 -Compress
if ($lab) { [IO.File]::WriteAllText($env:VIEWPORT_LAB_RESULT,$out,[Text.UTF8Encoding]::new($false)) }
else { [Console]::Write($out) }
