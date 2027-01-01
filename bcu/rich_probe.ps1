# Independent reader for the disposable fixture only. No TOM calls or text export.
$ErrorActionPreference = 'Stop'
if ($env:RICH_LAB_DESKTOP -cnotmatch '^BcuRichLab[0-9a-f]{32}$') { throw 'Lab only' }
$q=[IO.File]::ReadAllText($env:RICH_LAB_REQUEST) | ConvertFrom-Json
$child = [IntPtr][long]$q.child
$report = @{ok=$false}
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class LabReader {
    [DllImport("user32.dll",CharSet=CharSet.Unicode)]
    static extern IntPtr SendMessageTimeout(IntPtr h,uint m,IntPtr w,StringBuilder b,uint flags,uint timeout,out IntPtr result);
    public static string Plain(IntPtr h) {
        var text=new StringBuilder(256);
        IntPtr r;
        if (SendMessageTimeout(h,13,new IntPtr(256),text,0x23,400,out r)==IntPtr.Zero || r.ToInt64()!=text.Length)
            throw new InvalidOperationException();
        return text.ToString();
    }
}
'@
try {
    [RichGuard]::Start([IntPtr][long]$q.hwnd,[uint32]$q.pid,$env:RICH_LAB_DESKTOP,[IntPtr]::Zero)
    if (-not [RichGuard]::Check()) {throw 'focus'}
    Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes,UIAutomationClientsideProviders
    $proxies=[UIAutomationClientsideProviders.UIAutomationClientSideProviders]::ClientSideProviderDescriptionTable
    try {[Windows.Automation.ClientSettings]::RegisterClientSideProviders($proxies)}
    catch {
        if ($_.Exception.InnerException -isnot [NullReferenceException]) {throw}
        [Windows.Automation.ClientSettings]::RegisterClientSideProviders($proxies)
    }
    $el=[Windows.Automation.AutomationElement]::FromHandle($child)
    if ($el.Current.ProcessId -ne [int]$q.pid -or $el.Current.IsPassword) {throw 'target'}
    $pattern=$el.GetCurrentPattern([Windows.Automation.TextPattern]::Pattern)
    $range=$pattern.DocumentRange
    $content=$range.GetText(256).Replace([string][char]13+[string][char]10,[string][char]13)
    $cn1=[string][char]0x5f00+[char]0x59cb
    $cn2=[string][char]0x659c+[char]0x4f53
    $cn3=[string][char]0x7ed3+[char]0x5c3e
    $suffix=[string][char]0x8ffd+[char]0x52a0+[char]0x4e2d+[char]0x6587
    $expected=$cn1+' Bold '+$cn2+[char]13+$cn3+$suffix
    if ($q.again) { $expected += [string][char]0x7eed+[char]0x5199 }
    $plain=[LabReader]::Plain($child).Replace([string][char]13+[string][char]10,[string][char]13)
    $report.plain_exact=[string]::Equals($plain,$expected,[StringComparison]::Ordinal)
    # Some older RichEdit providers include TOM's trailing paragraph mark.
    $report.has_final_mark=($q.control_class -ceq 'RichEdit20W' -and
        [string]::Equals($content,$expected+[char]13,[StringComparison]::Ordinal))
    $report.text_exact=($report.has_final_mark -or [string]::Equals($content,$expected,[StringComparison]::Ordinal))
    $bold=$range.FindText('Bold',$false,$false)
    $italic=$range.FindText($cn2,$false,$false)
    $report.bold=($bold.GetAttributeValue([Windows.Automation.TextPattern]::FontWeightAttribute) -ge 700)
    $report.italic=($italic.GetAttributeValue([Windows.Automation.TextPattern]::IsItalicAttribute) -eq $true)
    $report.underlined=([int]$italic.GetAttributeValue([Windows.Automation.TextPattern]::UnderlineStyleAttribute) -gt 0)
    $report.distinct_colors=($bold.GetAttributeValue([Windows.Automation.TextPattern]::ForegroundColorAttribute) -ne
                             $italic.GetAttributeValue([Windows.Automation.TextPattern]::ForegroundColorAttribute))
    $ranges=$pattern.GetSelection()
    $selectionText=if ($q.again) { '' } else { 'Bold' }
    $report.selection_exact=($ranges.Count -eq 1 -and [string]$ranges[0].GetText(20) -ceq $selectionText)
    $report.ok=([RichGuard]::Check() -and $report.text_exact -and $report.plain_exact -and $report.selection_exact -and
                $report.bold -and $report.italic -and $report.underlined -and $report.distinct_colors)
} catch {
    $report.line=[int]$_.InvocationInfo.ScriptLineNumber
} finally {
    [RichGuard]::Stop()
}
[IO.File]::WriteAllText($env:RICH_LAB_RESULT, ($report | ConvertTo-Json -Depth 4 -Compress))
