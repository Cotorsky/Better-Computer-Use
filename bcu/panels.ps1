# Bounded read-only UIA traversal. Never fetch text, names, addresses, IDs or rectangles.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Add-Type -AssemblyName UIAutomationClientsideProviders
$providers=[UIAutomationClientsideProviders.UIAutomationClientSideProviders]::ClientSideProviderDescriptionTable
try {
    [Windows.Automation.ClientSettings]::RegisterClientSideProviders($providers)
} catch {
    if ($_.Exception.InnerException -isnot [NullReferenceException]) { throw }
    [Windows.Automation.ClientSettings]::RegisterClientSideProviders($providers)
}

function Get-PanelMap([long]$Target,[int]$Owner,[int]$Limit) {
    if ($Target -le 0 -or $Owner -le 0 -or $Limit -lt 1 -or $Limit -gt 160) {
        throw 'INVALID_ARGUMENT'
    }
    $root=[Windows.Automation.AutomationElement]::FromHandle([IntPtr]$Target)
    if ($root.Current.ProcessId -ne $Owner) { throw 'TARGET_CHANGED' }
    # A late password box may lie beyond the reporting budget. Query its
    # boolean marker before enumerating any pattern, never its value.
    $private=[Windows.Automation.PropertyCondition]::new(
        [Windows.Automation.AutomationElement]::IsPasswordProperty,$true)
    if ($root.Current.IsPassword -or
        $null -ne $root.FindFirst([Windows.Automation.TreeScope]::Descendants,$private)) {
        return @{ok=$false;error='SENSITIVE_WINDOW'}
    }
    $walker=[Windows.Automation.TreeWalker]::ControlViewWalker
    $queue=[Collections.Generic.Queue[object]]::new()
    $queue.Enqueue(@($root, -1, 0))
    $rows=[Collections.Generic.List[object]]::new()
    $clock=[Diagnostics.Stopwatch]::StartNew()
    $truncated=$false
    $inaccessible=0
    $foreign=0
    $visited=0
    while ($queue.Count -gt 0) {
        if ($visited -ge $Limit -or $clock.ElapsedMilliseconds -gt 2800) { $truncated=$true; break }
        $item=$queue.Dequeue()
        $el=$item[0]
        $parent=$item[1]
        $depth=$item[2]
        $visited++
        try {
            if ($el.Current.ProcessId -ne $Owner) { $foreign++; continue }
            if ($el.Current.IsPassword) { return @{ok=$false;error='SENSITIVE_WINDOW'} }
            $role=$el.Current.ControlType.ProgrammaticName.Split('.')[-1]
            if ($role -notin @('Window','Document','Pane','Group','List','ListItem','Tree','TreeItem','DataGrid','Table','DataItem',
                              'Tab','TabItem','ToolBar','MenuBar','MenuItem','Edit','Button','CheckBox','ComboBox','RadioButton',
                              'ScrollBar','Slider','Custom','Hyperlink','Text','Image')) { $role='Other' }
            if ($el.Current.HasKeyboardFocus -and $role -ne 'Document') {
                return @{ok=$false;error='FOCUSED_ELEMENT'}
            }
            $framework=$el.Current.FrameworkId
            if ($framework -notin @('WPF','Win32','WinForm','WinUI','XAML','Chrome','Chromium','DirectUI','Qt','Qt5','Qt6','MSAA')) {
                $framework='Other'
            }
            $pos=$rows.Count
            $visible=$el.Current.IsEnabled -and -not $el.Current.IsOffscreen
            $row=@{
                parent=$parent;role=$role;framework=$framework;visible=$visible
                scroll=$false;edit=$false;select=$false;invoke=$false;expand=$false;toggle=$false
            }
            if ($visible) {
                $row.scroll=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsScrollPatternAvailableProperty)
                $row.invoke=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsInvokePatternAvailableProperty)
                $row.select=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsSelectionItemPatternAvailableProperty)
                $row.expand=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsExpandCollapsePatternAvailableProperty)
                $row.toggle=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsTogglePatternAvailableProperty)
                if ($role -eq 'Edit') {
                    $row.edit=[bool]$el.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsValuePatternAvailableProperty)
                }
            }
            $rows.Add($row)
            if ($depth -ge 24) { $truncated=$true; continue }
            $child=$walker.GetFirstChild($el)
            while ($null -ne $child) {
                if ($queue.Count + $visited -ge $Limit -or $clock.ElapsedMilliseconds -gt 2800) {
                    $truncated=$true; break
                }
                $queue.Enqueue(@($child,$pos,($depth+1)))
                $child=$walker.GetNextSibling($child)
            }
        } catch { $inaccessible++ }
    }
    if ($root.Current.ProcessId -ne $Owner) {throw 'TARGET_CHANGED'}
    return @{ok=$true;rows=$rows.ToArray();inaccessible=$inaccessible;foreign=$foreign;truncated=$truncated}
}
