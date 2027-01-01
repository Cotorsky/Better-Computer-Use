# Acknowledgement means that the non-input desktop guard observed no focus.
$prefix = $env:STOCK_DESKTOP
$failed = [Threading.EventWaitHandle]::OpenExisting($prefix+'failed')
try {
    $ready = [Threading.EventWaitHandle]::OpenExisting($prefix+'ready')
    $request = [Threading.EventWaitHandle]::OpenExisting($prefix+'request')
    $reply = [Threading.EventWaitHandle]::OpenExisting($prefix+'reply')
    $stop = [Threading.EventWaitHandle]::OpenExisting($prefix+'stop')
    [PrivateStockGuard]::Start([IntPtr][long]$env:STOCK_HWND,[uint32]$env:STOCK_PID,$prefix)
    if (-not [PrivateStockGuard]::Check()) { throw 'PRIVATE_FOCUS_CHANGED' }
    $null = $ready.Set()
    while (-not $stop.WaitOne(0)) {
        $answer = $request.WaitOne(5)
        if (-not [PrivateStockGuard]::Check()) { throw 'PRIVATE_FOCUS_CHANGED' }
        if ($answer) { $null = $reply.Set() }
    }
} catch {
    $null = $failed.Set()
} finally {
    [PrivateStockGuard]::Stop()
}
