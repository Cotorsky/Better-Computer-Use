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
if ($root.Current.ProcessId -ne $owner) { throw 'Identity' }
$walker = [Windows.Automation.TreeWalker]::ControlViewWalker
$queue = [Collections.Generic.Queue[object]]::new()
$queue.Enqueue(@($root,0))
$nodes = [Collections.Generic.List[object]]::new()
$skipped = 0
$examined = 0
$truncated = $false
$timer = [Diagnostics.Stopwatch]::StartNew()
while ($queue.Count -gt 0) {
    if ($examined -ge $limit -or $timer.ElapsedMilliseconds -gt 3200) { $truncated=$true; break }
    $pair = $queue.Dequeue()
    $el = $pair[0]
    $depth = $pair[1]
    $examined++
    try {
        if ($el.Current.ProcessId -ne $owner -or $el.Current.IsPassword) { $skipped++; continue }
        $type = $el.Current.ControlType.ProgrammaticName.Split('.')[-1]
        $framework=$el.Current.FrameworkId
        if ($framework -notin @('Win32','WinForm','XAML','WPF','Qt','Qt5','Qt6','Chrome','Chromium','MSAA','WinUI','DirectUI','Firefox')) {
            $framework='other'
        }
        $nodes.Add(@{
            depth=$depth
            role=$type
            framework=$framework
            enabled=$el.Current.IsEnabled
            offscreen=$el.Current.IsOffscreen
            can_select_item=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsSelectionItemPatternAvailableProperty)
            can_toggle=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsTogglePatternAvailableProperty)
            can_expand=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsExpandCollapsePatternAvailableProperty)
            can_value=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsValuePatternAvailableProperty)
            can_text=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsTextPatternAvailableProperty)
            keyboard_focusable=$el.Current.IsKeyboardFocusable
            can_scroll=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsScrollPatternAvailableProperty)
            can_invoke=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsInvokePatternAvailableProperty)
        })
        if ($depth -ge 22 -or ($queue.Count + $examined) -ge $limit) { $truncated=$true; continue }
        $child=$walker.GetFirstChild($el)
        while ($null -ne $child) {
            $queue.Enqueue(@($child,($depth+1)))
            if (($queue.Count + $examined) -ge $limit) { $truncated=$true; break }
            $child=$walker.GetNextSibling($child)
        }
    } catch { $skipped++ }
}
if ($root.Current.ProcessId -ne $owner) { throw 'Identity' }
[Console]::Write((@{ok=$true; nodes=$nodes.ToArray(); skipped=$skipped; truncated=$truncated; method='UIAutomation'} | ConvertTo-Json -Depth 6 -Compress))
