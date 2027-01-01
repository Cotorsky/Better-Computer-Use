$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type -AssemblyName UIAutomationClientsideProviders
$providers = [UIAutomationClientsideProviders.UIAutomationClientSideProviders]::ClientSideProviderDescriptionTable
try {
    [Windows.Automation.ClientSettings]::RegisterClientSideProviders($providers)
} catch {
    if ($_.Exception.InnerException -isnot [NullReferenceException]) { throw }
    [Windows.Automation.ClientSettings]::RegisterClientSideProviders($providers)
}
$request = [Console]::In.ReadToEnd() | ConvertFrom-Json
$root = [Windows.Automation.AutomationElement]::FromHandle([IntPtr][long]$request[0])
$owner = [int]$request[1]
$limit = [int]$request[2]
$target = [long]$request[3]
if ($root.Current.ProcessId -ne $owner -or $limit -lt 1 -or $limit -gt 160) { throw 'Identity' }

function Get-ControlCapabilities($element, $depth) {
    $current = $element.Current
    if ($current.ProcessId -ne $owner -or $current.IsPassword) { throw 'Private' }
    $framework = switch ($current.FrameworkId) {
        'Win32' {'Win32'}
        'WinForm' {'WinForm'}
        'WPF' {'WPF'}
        'XAML' {'XAML'}
        'Qt' {'Qt'}
        'Qt5' {'Qt'}
        'Qt6' {'Qt'}
        'Chrome' {'Chrome'}
        'Chromium' {'Chromium'}
        'MSAA' {'MSAA'}
        'WinUI' {'WinUI'}
        'DirectUI' {'DirectUI'}
        'Firefox' {'Firefox'}
        default {'other'}
    }
    $handle = [long]$current.NativeWindowHandle -band 4294967295L
    return @{
        depth=$depth
        framework=$framework
        role=$current.ControlType.ProgrammaticName.Split('.')[-1]
        child_hwnd=$handle
        enabled=$current.IsEnabled
        offscreen=$current.IsOffscreen
        can_toggle=[bool]$element.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsTogglePatternAvailableProperty)
        can_select=[bool]$element.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsSelectionPatternAvailableProperty)
        can_select_item=[bool]$element.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsSelectionItemPatternAvailableProperty)
        can_invoke=[bool]$element.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsInvokePatternAvailableProperty)
        can_expand=[bool]$element.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsExpandCollapsePatternAvailableProperty)
    }
}

$queue = [Collections.Generic.Queue[object]]::new()
if ($target) {
    $queue.Enqueue(@([Windows.Automation.AutomationElement]::FromHandle([IntPtr]$target),1))
} else {
    $queue.Enqueue(@($root,0))
}
$walker = [Windows.Automation.TreeWalker]::ControlViewWalker
$nodes = [Collections.Generic.List[object]]::new()
$timer = [Diagnostics.Stopwatch]::StartNew()
$truncated = $false
$skipped = 0
$count = 0
while ($queue.Count -gt 0) {
    if ($count -ge $limit -or $timer.ElapsedMilliseconds -gt 2700) { $truncated=$true; break }
    $pair = $queue.Dequeue()
    $count++
    $el = $pair[0]
    $depth = $pair[1]
    try {
        $nodes.Add((Get-ControlCapabilities $el $depth))
        if ($target) { break }
        if ($depth -ge 12 -or ($queue.Count + $count) -ge $limit) { $truncated=$true; continue }
        $child = $walker.GetFirstChild($el)
        while ($null -ne $child) {
            $queue.Enqueue(@($child, ($depth+1)))
            if (($queue.Count + $count) -ge $limit) { $truncated=$true; break }
            $child = $walker.GetNextSibling($child)
        }
    } catch { $skipped++ }
}
if ($root.Current.ProcessId -ne $owner) { throw 'Identity' }
[Console]::Write((@{ok=$true; nodes=$nodes.ToArray(); skipped=$skipped; truncated=$truncated; method='UIAutomation'} | ConvertTo-Json -Depth 5 -Compress))
