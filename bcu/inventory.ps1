# Bounded, on-demand inventory. Never collect command lines, file paths or window text.
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$mode=[Console]::In.ReadToEnd()
if($mode -notin @('running','installed')) { throw 'MODE' }
$report=@{processes=@(Get-Process | Select-Object -ExpandProperty ProcessName -Unique -First 4096)}
if($mode -eq 'installed') {
    $keys=@('HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
        'HKCU:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*')
    $report.registry=@(Get-ItemProperty -Path $keys -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -and $_.SystemComponent -ne 1 -and -not $_.ParentKeyName -and
            $_.ReleaseType -notmatch 'Update|Hotfix' } |
        Select-Object -ExpandProperty DisplayName -Unique -First 4096)
    try {
        $report.packages=@(Get-AppxPackage -ErrorAction Stop |
            Where-Object {-not $_.IsFramework -and -not $_.IsResourcePackage -and -not $_.NonRemovable} |
            Select-Object -ExpandProperty Name -Unique -First 4096)
    } catch {}
    try {
        $report.shortcuts=@(Get-StartApps -ErrorAction Stop | Select-Object -ExpandProperty Name -Unique -First 4096)
    } catch {}
}
[Console]::Write(($report|ConvertTo-Json -Depth 3 -Compress))
