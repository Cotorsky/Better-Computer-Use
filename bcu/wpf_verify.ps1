# Independent readback on a non-input test desktop only.
if ($env:WPF_LAB_DESKTOP -cnotmatch '^BcuWpfLab[0-9a-f]{32}$') { throw 'BAD_PHASE' }
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root = [Windows.Automation.AutomationElement]::FromHandle($handle)
if ($root.Current.ProcessId -ne $owner -or $root.Current.FrameworkId -ne 'WPF') { throw 'BAD_TARGET' }
$tree = $root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
if ($tree.Count -gt 160) { throw 'BAD_TREE' }
$byID = @{}
$report.roles = @{}
foreach ($node in $tree) {
    if ($node.Current.ProcessId -ne $owner -or $node.Current.IsPassword) { continue }
    $role = $node.Current.ControlType.ProgrammaticName.Split('.')[-1]
    $report.roles[$role] = 1 + [int]$report.roles[$role]
    $id = $node.Current.AutomationId
    if ($id -in @('Outline','Notes','Examples','ReadOnly')) {
        if ($byID.ContainsKey($id)) { throw 'AMBIGUOUS' }
        $byID[$id] = $node
    }
}
Confirm-Target
$report.method = $req.method
$report.before = $report.after = -1
if ($req.action -eq 'wpf.check') {
    $pattern = $byID.Outline.GetCurrentPattern([Windows.Automation.TogglePattern]::Pattern)
    $report.after = [int]$pattern.Current.ToggleState
    $report.desired = 1
} elseif ($req.action -eq 'wpf.select') {
    $pattern = $byID.Examples.GetCurrentPattern([Windows.Automation.SelectionPattern]::Pattern)
    $chosen = $pattern.Current.GetSelection()
    if ($chosen.Count -eq 1 -and $chosen[0].Current.Name -ceq 'Example 02') { $report.after=2 }
    $report.desired = 2
} elseif ($req.action -eq 'wpf.scroll') {
    $pattern = $byID.Examples.GetCurrentPattern([Windows.Automation.ScrollPattern]::Pattern)
    $items = [int][Math]::Round(40 * (100 - $pattern.Current.VerticalViewSize) / 100)
    $report.after = [int][Math]::Round($pattern.Current.VerticalScrollPercent * $items / 100)
    $report.desired = 1
    if ($report.after -le 0) { throw 'NOT_SCROLLED' }
} elseif ($req.action -eq 'wpf.append') {
    $pattern = $byID.Notes.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)
    $prefix = if ($req.initial -eq 'blank') { '' } else { 'Original' }
    if ($pattern.Current.Value -cne ($prefix + [char]0x4E2D + [char]0x6587)) { throw 'TEXT_MISMATCH' }
    $report.after = $pattern.Current.Value.Length
    $report.desired = $prefix.Length + 2
} else { throw 'BAD_OPERATION' }
$report.before = $report.after
