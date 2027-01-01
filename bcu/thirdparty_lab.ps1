# Only the independent verification process in the synthetic lab uses the
# managed reader. The process that performs an operation never loads it.
$action = $env:QT_LAB_ACTION
if ($env:QT_LAB_DESKTOP -cnotmatch '^BcuQtLab[0-9a-f]{32}$') { throw 'BAD_PHASE' }
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
Mark-Stage 'root'
$root = [Windows.Automation.AutomationElement]::FromHandle($handle)
if ($root.Current.ProcessId -ne $owner -or $root.Current.NativeWindowHandle -ne $handle.ToInt64()) { throw 'BAD_TARGET' }
Mark-Stage 'tree'
$tree = $root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
if ($tree.Count -gt 128) { throw 'BAD_TREE' }
Mark-Stage 'roles'
$roles = @{}
$groups = @{}
foreach ($node in $tree) {
    if ($node.Current.ProcessId -ne $owner -or $node.Current.IsPassword) { throw 'BAD_NODE' }
    $role = $node.Current.ControlType.ProgrammaticName.Split('.')[-1]
    if (-not $groups.ContainsKey($role)) { $groups[$role] = @() }
    $groups[$role] += $node
    $roles[$role] = $groups[$role].Count
}
$report.roles = $roles
Mark-Stage 'pattern'
if ($action -eq 'toggle') {
    if ($roles.CheckBox -ne 1) { throw 'AMBIGUOUS' }
    $element = $groups.CheckBox[0]
    $pattern = $element.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern)
    $report.method = 'Toggle'
    $read = { [int]$pattern.Current.ToggleState }
    $desired = 1
} elseif ($action -eq 'select') {
    if ($roles.List -ne 1 -or $roles.ListItem -lt 3) { throw 'AMBIGUOUS' }
    $element = $groups.ListItem[2]
    if ($element.Current.Name -cne 'Example 02' -or $groups.ListItem[0].Current.Name -cne 'Example 00') { throw 'BAD_ITEM' }
    $pattern = $element.GetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern)
    $selection = $groups.List[0].GetCurrentPattern([Windows.Automation.SelectionPattern]::Pattern)
    $report.method = 'SelectionItem.Select'
    $read = {
        $selected = $selection.Current.GetSelection()
        if ($selected.Count -ne 1) { throw 'AMBIGUOUS_SELECTION' }
        if ([Windows.Automation.Automation]::Compare($selected[0],$groups.ListItem[0])) { return 0 }
        if ([Windows.Automation.Automation]::Compare($selected[0],$element) -and $pattern.Current.IsSelected) { return 2 }
        throw 'UNKNOWN_SELECTION'
    }
    $desired = 2
} elseif ($action -eq 'value') {
    if ($roles.Edit -ne 1) { throw 'AMBIGUOUS' }
    $element = $groups.Edit[0]
    $pattern = $element.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)
    $report.method = 'Value'
    $read = {
        if ($pattern.Current.Value -ceq 'Original') { return 8 }
        if ($pattern.Current.Value -ceq ('Original'+[char]0x4E2D+[char]0x6587)) { return 10 }
        throw 'UNKNOWN_TEXT'
    }
    $desired = 10
} elseif ($action -eq 'scroll') {
    if ($roles.List -ne 1) { throw 'AMBIGUOUS' }
    $list = $groups.List[0]
    if ($list.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::IsScrollPatternAvailableProperty)) {
        throw 'UNTESTED_SCROLL_PATTERN'
    } else {
        if ($roles.ScrollBar -ne 1) { throw 'NO_SCROLL_PROVIDER' }
        $element = $groups.ScrollBar[0]
        $pattern = $element.GetCurrentPattern([Windows.Automation.RangeValuePattern]::Pattern)
        if ($pattern.Current.IsReadOnly -or $pattern.Current.Minimum -ne 0 -or $pattern.Current.Maximum -lt 3) {
            throw 'NOT_SCROLLABLE'
        }
        $read = { [double]$pattern.Current.Value }
        $desired = 3
        $report.method = 'ScrollBar.RangeValue'
    }
} else { throw 'BAD_OPERATION' }
if (-not $element.Current.IsEnabled -or $element.Current.ProcessId -ne $owner) { throw 'BAD_TARGET' }
Mark-Stage 'read'
$report.before = & $read
$report.desired = $desired
if (-not [QtGuard]::Check()) { throw 'FOCUS_GUARD' }
$report.after = & $read
