# The loader prepends the shared fail-closed WinEvent guard, renamed RichGuard.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
// RICH_BOUNDARY_RULES
public static class RichNative {
    [DllImport("oleacc.dll")]
    static extern int AccessibleObjectFromWindow(IntPtr h, uint id, ref Guid iid,
        [MarshalAs(UnmanagedType.IUnknown)] out object result);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr h, uint kind);
    [DllImport("user32.dll")] static extern int GetDlgCtrlID(IntPtr h);
    [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr h, int kind);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowUnicode(IntPtr h);
    [DllImport("user32.dll")] static extern bool GetWindowDisplayAffinity(IntPtr h, out uint flags);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h,StringBuilder name,int size);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern uint RealGetWindowClass(IntPtr h,StringBuilder name,uint size);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern uint GetWindowLong(IntPtr h,int field);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr SendMessageTimeout(IntPtr h,uint msg,IntPtr wp,IntPtr lp,uint flags,uint timeout,out IntPtr value);
    static IntPtr root, edit;
    static uint owner;
    static string expected;
    static int id;
    static int Read(uint msg) {
        IntPtr result;
        if (SendMessageTimeout(edit,msg,IntPtr.Zero,IntPtr.Zero,0x23,250,out result)==IntPtr.Zero)
            throw new InvalidOperationException();
        return unchecked((int)result.ToInt64());
    }
    public static void Bind(IntPtr hwnd,IntPtr child,uint pid,string kind,int controlId) {
        root=hwnd; edit=child; owner=pid; expected=kind; id=controlId;
        if ((expected!="RICHEDIT50W" && expected!="RichEdit20W") || id<1 || id>=65535)
            throw new InvalidOperationException();
        Check();
    }
    public static void Check() {
        uint pid, childPid, flags;
        var name = new StringBuilder(256);
        var real = new StringBuilder(256);
        uint thread=GetWindowThreadProcessId(root,out pid);
        uint childThread=GetWindowThreadProcessId(edit,out childPid);
        if (pid!=owner || childPid!=owner || thread==0 || thread!=childThread
            || GetParent(edit)!=root || GetAncestor(edit,2)!=root || GetDlgCtrlID(edit)!=id
            || !IsWindowEnabled(edit) || !IsWindowEnabled(root) || IsIconic(root)
            || !IsWindowVisible(root) || !IsWindowVisible(edit) || !IsWindowUnicode(edit)
            || GetClassName(edit,name,256)==0 || RealGetWindowClass(edit,real,256)==0
            || name.ToString()!=expected || real.ToString()!=expected
            || !GetWindowDisplayAffinity(root,out flags) || flags!=0)
            throw new InvalidOperationException();
        IntPtr current=GetWindow(root,5);
        int matches=0, scanned=0;
        while (current!=IntPtr.Zero) {
            if (++scanned>1024) throw new InvalidOperationException();
            if (GetDlgCtrlID(current)==id) matches++;
            current=GetWindow(current,2);
        }
        uint style=GetWindowLong(edit,-16);
        if (matches!=1 || (style & 0x40000000)==0 || (style & 0x2438)!=0 || Read(0xD2)!=0)
            throw new InvalidOperationException();
    }
    public static object Document() {
        Check();
        Guid iid=new Guid("8CC497C0-A1DF-11CE-8098-00AA0047BE5D"); // ITextDocument
        object doc;
        int status=AccessibleObjectFromWindow(edit,0xfffffff0,ref iid,out doc);
        if (status!=0 || doc==null) throw new InvalidOperationException();
        return doc;
    }
    public static bool ReadOnly() { return (GetWindowLong(edit,-16) & 0x800)!=0; }
    public static int Limit() { return Read(0xD5); }
    public static int[] Span() {
        int packed=Read(0xB0);
        if (packed==-1) throw new InvalidOperationException();
        return new []{packed & 65535,(packed >> 16) & 65535};
    }
    public static void SelectRange(int start,int end) {
        Check();
        if (start<0 || end<start || end>8192 || ReadOnly()) throw new InvalidOperationException();
        IntPtr result;
        if (SendMessageTimeout(edit,0xB1,(IntPtr)start,(IntPtr)end,0x23,300,out result)==IntPtr.Zero)
            throw new InvalidOperationException();
    }
}
'@

$lab = -not [string]::IsNullOrEmpty($env:RICH_LAB_DESKTOP)
$report = @{ok=$false; stage='identity'; attempted=$false}
function Confirm-Target {
    if (-not [RichGuard]::Check()) { throw 'FOCUS_GUARD' }
    if ([string]([Diagnostics.Process]::GetProcessById($owner).StartTime.ToFileTimeUtc()) -ne $req.birth) {
        throw 'TARGET_CHANGED'
    }
    [RichNative]::Check()
}

function Get-Digest([string] $value) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::Unicode.GetBytes($value))).Replace('-','').ToLowerInvariant()
    } finally { $sha.Dispose() }
}

function Get-State {
    $count = [int]$doc.Range(0,0).StoryLength - 1
    if ($count -lt 0 -or $count -gt 8192) { throw 'RICH_STORY_LIMIT' }
    $selection = [RichNative]::Span()
    if ($selection[0] -gt $selection[1] -or $selection[1] -gt $count) { throw 'BAD_SELECTION' }
    $full = $doc.Range(0,$count)
    if ($full.Start -ne 0 -or $full.End -ne $count) { throw 'INCOMPLETE_STORY' }
    if ($full.Font.Hidden -ne 0 -or $full.Font.Protected -ne 0) { throw 'PROTECTED_CONTENT' }
    $body = [string]$full.Text
    if ($body.Length -ne $count -or $body -match '[\u0000\uFFFC]') { throw 'COMPLEX_STORY' }
    $runs = [Collections.Generic.List[object]]::new()
    $styles = [Collections.Generic.List[object]]::new()
    $bold=0; $italic=0; $underlined=0
    $start=0
    while ($start -lt $count) {
        if ($runs.Count -ge 64) { throw 'RICH_FORMAT_LIMIT' }
        $characters = $doc.Range($start,$start)
        $paragraph = $doc.Range($start,$start)
        [void]$characters.MoveEnd(13,1) # tomCharFormat
        [void]$paragraph.MoveEnd(14,1)  # tomParaFormat
        $end=[Math]::Min($count,[Math]::Min([int]$characters.End,[int]$paragraph.End))
        if ($end -le $start) { throw 'RICH_FORMAT_UNAVAILABLE' }
        $run = $doc.Range($start,$end)
        $font = $run.Font.Duplicate
        $para = $run.Para.Duplicate
        if (-not $font -or -not $para -or $font.Hidden -ne 0 -or $font.Protected -ne 0) {
            throw 'PROTECTED_CONTENT'
        }
        if ($font.Bold -eq -1) { $bold+=$end-$start }
        if ($font.Italic -eq -1) { $italic+=$end-$start }
        if ($font.Underline -gt 0) { $underlined+=$end-$start }
        $runs.Add(@{start=$start; end=$end; font=$font; para=$para})
        # Include common TOM attributes in the preview digest. Object equality
        # separately checks complete duplicated properties around the operation.
        $styles.Add(@($start,$end,$font.Name,$font.Size,$font.Weight,$font.Bold,$font.Italic,
            $font.Underline,$font.StrikeThrough,$font.ForeColor,$font.BackColor,$font.LanguageID,
            $font.Position,$font.Spacing,$font.Kerning,$font.Superscript,$font.Subscript,
            $para.Alignment,$para.FirstLineIndent,$para.LeftIndent,$para.RightIndent,
            $para.SpaceAfter,$para.SpaceBefore,$para.LineSpacing,$para.LineSpacingRule,$para.ListType,
            $para.ListLevelIndex,$para.TabCount))
        $start=$end
    }
    $limit = [RichNative]::Limit()
    $digest=Get-Digest ((@($body,$selection,$limit,$styles.ToArray())) | ConvertTo-Json -Depth 6 -Compress)
    return @{text=$body; runs=$runs; selection=$selection; count=$count; limit=$limit; digest=$digest;
             bold=$bold; italic=$italic; underlined=$underlined}
}

function Confirm-Prefix($state,[string] $suffix) {
    $wanted=$state.text+$suffix
    $length = [int]$doc.Range(0,0).StoryLength - 1
    if ($length -ne $wanted.Length -or -not [string]::Equals([string]$doc.Range(0,$length).Text,$wanted,[StringComparison]::Ordinal)) {
        throw 'STORY_CHANGED'
    }
    foreach ($item in $state.runs) {
        $current=$doc.Range($item.start,$item.end)
        if ($current.Font.IsEqual($item.font) -ne -1 -or $current.Para.IsEqual($item.para) -ne -1) {
            throw 'FORMATTING_CHANGED'
        }
    }
}

try {
    $req=if ($lab) { [IO.File]::ReadAllText($env:RICH_LAB_REQUEST) | ConvertFrom-Json }
         else { [Console]::In.ReadToEnd() | ConvertFrom-Json }
    $handle=[IntPtr][long]$req.hwnd
    $child=[IntPtr][long]$req.child
    $owner=[uint32]$req.pid
    [RichGuard]::Start($handle,$owner,[string]$env:RICH_LAB_DESKTOP,[IntPtr][long]$req.start_foreground)
    [RichNative]::Bind($handle,$child,$owner,[string]$req.control_class,[int]$req.control_id)
    Confirm-Target
    $report.stage='document'
    $doc=[RichNative]::Document()
    $report.read_only = [RichNative]::ReadOnly()
    if ($req.phase -eq 'metadata') {
        $report.units=[int]$doc.Range(0,0).StoryLength-1
        $report.selection=[RichNative]::Span()
    } else {
        $report.stage='snapshot'
        $state=Get-State
        $report.units=$state.count
        $report.selection=$state.selection
        $report.format_runs=$state.runs.Count
        $report.bold_units=$state.bold
        $report.italic_units=$state.italic
        $report.underlined_units=$state.underlined
        $report.stage='validate'
        Confirm-Prefix $state ''
        if ($req.phase -eq 'find' -and $req.action -eq 'rich.find') {
            $needle=[string]$req.needle
            if (-not $needle.Length) { throw 'INVALID_FIND' }
            $report.matches=0
            $at=0
            while ($at -lt $state.count) {
                $found=$state.text.IndexOf($needle,$at,[StringComparison]::Ordinal)
                if ($found -lt 0) {break}
                $report.matches++
                $at=$found+1
            }
            if ($report.matches -eq 0) {
                $report.range_status='no_match'
            } elseif ($report.matches -gt 1) {
                $report.range_status='ambiguous'
            } elseif ([RichBoundaries]::Check($state.text, ($at-1), ($at-1+$needle.Length))) {
                # The literal occurs, but selecting it would split a larger unit.
                $report.range_status='unsafe_boundary'
            } else {
                $report.range_status='unique'
                $report.start=$at-1
                $report.end=$report.start+$needle.Length
                $font=$doc.Range($report.start,$report.end).Font
                $report.match_bold=if ($font.Bold -in @(0,-1)) { $font.Bold -eq -1 } else { $null }
                $report.match_italic=if ($font.Italic -in @(0,-1)) { $font.Italic -eq -1 } else { $null }
                $report.match_underlined=if ($font.Underline -ge 0) { $font.Underline -gt 0 } else { $null }
            }
            Confirm-Prefix $state ''
        } elseif ($req.phase -in @('preview','apply')) {
            if ($report.read_only) { throw 'READ_ONLY_EDIT' }
            $suffix=''
            $cursor=$state.selection
            if ($req.action -eq 'rich.append') {
                if ($cursor[0] -ne $state.count -or $cursor[1] -ne $state.count) { throw 'CARET_NOT_AT_END' }
                $suffix=[string]$req.text
                if ($suffix.Length -lt 1 -or $suffix.Length -gt 512 -or $suffix -match '[\u0000-\u001f\u007f\ufffc]') {
                    throw 'INVALID_APPEND_TEXT'
                }
                if ($state.count+$suffix.Length -gt [Math]::Min($state.limit,8192)) { throw 'INSUFFICIENT_TEXT_CAPACITY' }
                if ([RichBoundaries]::Check(($state.text+$suffix), $state.count, $state.count)) {
                    throw 'INVALID_CHARACTER_BOUNDARY'
                }
                $report.append_units=$suffix.Length
            } elseif ($req.action -eq 'rich.select') {
                $a=[int]$req.start; $b=[int]$req.end
                $boundaryError = [RichBoundaries]::Check($state.text,$a,$b)
                if ($boundaryError) { throw $boundaryError }
                if ($null -ne $req.expect_text) {
                    $expectedWords = [string]$req.expect_text
                    if ($expectedWords.Length -ne $b-$a -or
                        $state.text.IndexOf($expectedWords,[StringComparison]::Ordinal) -ne $a -or
                        $state.text.LastIndexOf($expectedWords,[StringComparison]::Ordinal) -ne $a) {
                        throw 'EXPECTED_TEXT_NOT_UNIQUE_AT_RANGE'
                    }
                    $report.expected_text_confirmed=$true
                }
                $report.requested=@($a,$b)
            } else { throw 'UNKNOWN_ACTION' }
            if ($req.phase -eq 'preview') {
                $report.identity=$state.digest
            } else {
                if ($state.digest -cne $req.identity) { throw 'PREVIEW_STALE' }
                if ((Get-FileHash -LiteralPath $env:BCU_RICH_RULES -Algorithm SHA256).Hash -ne $req.rules_digest) {
                    throw 'RULES_CHANGED'
                }
                Confirm-Prefix $state ''
                Confirm-Target
                $now=[RichNative]::Span()
                if ($now[0] -ne $cursor[0] -or $now[1] -ne $cursor[1] -or [RichNative]::ReadOnly()) {
                    throw 'SELECTION_CHANGED'
                }
                $report.stage='commit'
                if (-not [string]::Equals([string]$doc.Range(0,$state.count).Text,$state.text,[StringComparison]::Ordinal) -or
                    [int]$doc.Range(0,0).StoryLength -ne ($state.count+1)) { throw 'STORY_CHANGED' }
                Confirm-Target
                if ($req.action -eq 'rich.append') {
                    $point=$doc.Range($state.count,$state.count)
                    if ($point.Start -ne $state.count -or $point.End -ne $state.count -or
                        [int]$point.StoryLength -ne ($state.count+1)) { throw 'PREVIEW_STALE' }
                    $report.attempted=$true
                    $point.Text=$suffix
                } elseif ($now[0] -ne $a -or $now[1] -ne $b) {
                    $report.attempted=$true
                    [RichNative]::SelectRange($a,$b)
                }
                $report.stage='readback'
                for ($i=0;$i -lt 8;$i++) { Start-Sleep -Milliseconds 20; Confirm-Target }
                Confirm-Prefix $state $suffix
                $actual=[RichNative]::Span()
                $report.after_units=$state.count+$suffix.Length
                $report.after_selection=$actual
                if ($req.action -eq 'rich.select') {
                    if ($actual[0] -ne $a -or $actual[1] -ne $b) { throw 'SELECTION_NOT_VERIFIED' }
                } elseif ($actual[0] -ne $actual[1] -or $actual[0] -notin @($state.count,$report.after_units)) {
                    throw 'UNEXPECTED_SELECTION'
                }
                $report.prefix_preserved=$true
                $report.format_preserved=$true
                $report.verified=$true
            }
        } elseif ($req.phase -ne 'status') { throw 'BAD_PHASE' }
    }
    Confirm-Target
    $report.ok=$true
    $report.stage='verified'
} catch {
    $report.error=if ($_.Exception.Message -cmatch '^[A-Z_]{3,48}$') { $_.Exception.Message } else { 'RICH_PROVIDER_UNAVAILABLE' }
    if ($lab) { $report.line=[int]$_.InvocationInfo.ScriptLineNumber }
} finally {
    $report.initially_active=[RichGuard]::InitiallyActive
    $report.activation_changed=[RichGuard]::ActiveChanged
    $report.foreground_changed=[RichGuard]::ForegroundChanged
    $report.keyboard_focus_changed=[RichGuard]::FocusChanged
    $report.focus_events=[RichGuard]::FocusEvents
    $report.foreground_events=[RichGuard]::ForegroundEvents
    $report.checks=[RichGuard]::Checks
    [RichGuard]::Stop()
}
$out=$report | ConvertTo-Json -Depth 4 -Compress
if ($lab) { [IO.File]::WriteAllText($env:RICH_LAB_RESULT,$out,[Text.UTF8Encoding]::new($false)) }
else { [Console]::Write($out) }
