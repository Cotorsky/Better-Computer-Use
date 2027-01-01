$report = @{ok=$false; attempted=$false}
$owner = [uint32]$env:STOCK_PID
$target = [IntPtr][long]$env:STOCK_HWND
$mode = $env:STOCK_ACTION
$ids = @{expand='summary-static'; 'invoke-summary'='summary-static'; popup='notes-popup';
         label='help-label'; nested='summary-target';
         'invoke-popup'='notes-popup'; select='part-one'; add='part-one'; text='notes-input';
         scroll='reading-body'}
try {
    [PrivateStockGuard]::Start($target,$owner,$env:STOCK_DESKTOP)
    if (-not [PrivateStockGuard]::Check()) {throw 'FOCUS_GUARD'}
    $test = [ElectronNative.Lab]::new()
    $test.Bind($target,$owner,$ids[$mode])
    $report.before = $test.State()
    if ($env:STOCK_PHASE -eq 'apply') {
        if ($test.FocusBefore -or -not [PrivateStockGuard]::Check()) {throw 'FOCUS_GUARD'}
        $report.attempted=$true
        $test.Act($mode)
    }
    for ($i=0;$i -lt 20;$i++) {
        Start-Sleep -Milliseconds 25
        $null=[PrivateStockGuard]::Check()
        $test.Check()
    }
    $test.Finish()
    $report.after = $test.State()
    if (-not [PrivateStockGuard]::Check() -or $test.LogicalChange -or $test.FocusBefore) {throw 'FOCUS_GUARD'}
    if ($env:STOCK_PHASE -ne 'passive' -and $report.after -ne 1) {throw 'READBACK_FAILED'}
    $report.ok=$true
} catch {
    $report.error = if ($_.Exception.Message -cmatch '^[A-Z_]{3,48}$') { $_.Exception.Message } else { 'UNAVAILABLE' }
    $report.hresult = $_.Exception.GetBaseException().HResult
} finally {
    if ($test) {
        $report.stage=$test.Stage
        $report.role=$test.Role
        $report.nodes=$test.Nodes
        $report.ids=$test.NamedIds
        $report.asar=$test.LocalArchive
        $report.expand=$test.HasExpand
        $report.invoke=$test.HasInvoke
        $report.selection=$test.HasSelection
        $report.value=$test.HasValue
        $report.scroll=$test.HasScroll
        $report.focus_before=$test.FocusBefore
        $report.focus_after=$test.FocusAfter
        $report.focusable=$test.Focusable
        $report.parent_expanded=$test.ParentExpanded
        $report.logical_change=$test.LogicalChange
    }
    $report.win32_focus_changed=[PrivateStockGuard]::FocusChanged
    $report.focus_events=[PrivateStockGuard]::FocusEvents
    $report.foreground_events=[PrivateStockGuard]::ForegroundEvents
    $report.checks=[PrivateStockGuard]::Checks
    [PrivateStockGuard]::Stop()
}
[IO.File]::WriteAllText($env:STOCK_RESULT,($report | ConvertTo-Json -Compress),[Text.UTF8Encoding]::new($false))
