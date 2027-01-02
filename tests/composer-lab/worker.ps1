$req=[IO.File]::ReadAllText($env:STOCK_REQUEST) | ConvertFrom-Json
$owner=[uint32]$env:STOCK_PID
$handle=[IntPtr][long]$env:STOCK_HWND
$report=@{ok=$false;stage="initial";attempted=$false}
function Check-Lab {
    if (-not [PrivateStockGuard]::Check()) { throw 'NATIVE_FOCUS_CHANGE' }
    $proc=[Diagnostics.Process]::GetProcessById($owner)
    if ($proc.MainModule.FileName -ine $req.exe -or
        [string]$proc.StartTime.ToFileTimeUtc() -ne $req.birth) { throw 'IDENTITY_CHANGE' }
}
function Read-Result {
    return @{value=$native.ValueNow;legacy=$native.LegacyNow;content=$native.TextNow;
        selection=$native.SelectionCount;collapsed=$native.Collapsed;at_end=$native.AtEnd;focused=$native.Focused;
        doc_focus=$native.DocumentFocus;weight=$native.Weight;font_type=$native.FontType;
        child_roles=$native.ChildRoles}
}
try {
    [PrivateStockGuard]::Start($handle,$owner,$env:STOCK_DESKTOP)
    Check-Lab
    $report.stage='start'
    $native=[ElectronNative.DraftProbe]::new()
    $native.Start($handle,$owner,[string]$req.file,[string]$req.id)
    Check-Lab
    $report.before=Read-Result
    $report.role=$native.RoleId
    $report.aria=$native.Aria
    $report.class=$native.ControlClass
    $report.readonly=$native.ReadOnly
    if($req.phase -eq "apply"){
        $report.stage='write'
        $native.SetSample([string]$req.old,[string]$req.change)
        for($i=0;$i -lt 10;$i++) {
            Start-Sleep -Milliseconds 30
            Check-Lab
        }
    }
    $report.stage='observe'
    $native.Probe()
    Check-Lab
    $report.after=Read-Result
    $report.stage='done'
    $report.ok=$true
} catch {
    $msg=$_.Exception.GetBaseException().Message
    $report.error=if ($msg -cmatch '^[A-Z_]{3,48}$') {$msg} else {'PROVIDER_REFUSED'}
} finally {
    if($null -ne $native){
        $report.auto_focus=$native.AutoFocus
        $report.attempted=$native.Attempted
    }
    $report.activation=[PrivateStockGuard]::ActiveChanged
    $report.native_focus=[PrivateStockGuard]::FocusChanged
    $report.checks=[PrivateStockGuard]::Checks
    $report.focus_events=[PrivateStockGuard]::FocusEvents
    $report.foreground_events=[PrivateStockGuard]::ForegroundEvents
    [PrivateStockGuard]::Stop()
}
[IO.File]::WriteAllText($env:STOCK_RESULT,($report|ConvertTo-Json -Depth 5 -Compress),[Text.UTF8Encoding]::new($false))
