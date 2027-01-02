# Windows PowerShell 5.1. The only two input frames are an app/action and a commit acknowledgement.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$WarningPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)

function Write-Receipt($row) {
    [Console]::Out.WriteLine(($row | ConvertTo-Json -Depth 3 -Compress))
    [Console]::Out.Flush()
}

# BEGIN NATIVE MEDIA ADAPTER
function Initialize-Provider {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
    $script:asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() |
        Where-Object { $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
            $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation?1' } | Select-Object -First 1
    Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
namespace BcuMedia {
    public sealed class Source {
        public string Image, AppId, Kind, FullPath;
        public int Pid;
        public long Birth;
        public bool Same(Source second) {
            return Pid == second.Pid && Birth == second.Birth && Image == second.Image &&
                   AppId == second.AppId && FullPath == second.FullPath && Kind == second.Kind;
        }
    }
    public static class Match {
        [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint rights, bool inherit, int pid);
        [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
        [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr handle,uint timeout);
        [DllImport("advapi32.dll")] static extern bool OpenProcessToken(IntPtr process, uint rights, out IntPtr token);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode)]
        static extern bool QueryFullProcessImageNameW(IntPtr process, int flags, StringBuilder path, ref int size);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode,ExactSpelling=true)]
        static extern int GetApplicationUserModelId(IntPtr process,ref int size,StringBuilder value);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode,ExactSpelling=true)]
        static extern int GetPackageFamilyName(IntPtr process,ref int size,StringBuilder value);
        [DllImport("kernel32.dll")]
        static extern bool GetProcessTimes(IntPtr process,out long birth,out long exit,out long kernel,out long user);
        public static bool SameSession(object first,object second) {
            if (Object.ReferenceEquals(first,second)) return true;
            if (!Marshal.IsComObject(first) || !Marshal.IsComObject(second)) return false;
            IntPtr one=Marshal.GetIUnknownForObject(first);
            try {
                IntPtr two=Marshal.GetIUnknownForObject(second);
                try { return one==two; } finally { Marshal.Release(two); }
            } finally { Marshal.Release(one); }
        }
        public static string WaitForCommit() {
            // Also bound the lease from the child's side if its parent stops servicing timers.
            var pending=System.Threading.Tasks.Task.Factory.StartNew<string>(Console.In.ReadLine);
            return pending.Wait(60000) ? pending.Result : null;
        }
        public static Source[] Discover(string[] images) {
            var rows=new Dictionary<string,Source>(StringComparer.OrdinalIgnoreCase);
            int sessionId;
            SecurityIdentifier user;
            using (var self=Process.GetCurrentProcess()) sessionId=self.SessionId;
            using (var owner=WindowsIdentity.GetCurrent()) user=owner.User;
            foreach (var image in images) {
                var candidates=Process.GetProcessesByName(Path.GetFileNameWithoutExtension(image));
                try {
                    foreach (var app in candidates) {
                        if (app.SessionId!=sessionId) continue;
                        IntPtr p=OpenProcess(0x101000,false,app.Id); // SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
                        if (p==IntPtr.Zero) throw new InvalidOperationException("UNVERIFIED_PLAYER_PROCESS");
                        try {
                            IntPtr token;
                            if (!OpenProcessToken(p,8,out token)) throw new InvalidOperationException("UNVERIFIED_PLAYER_PROCESS");
                            try {
                                using (var owner=new WindowsIdentity(token)) {
                                    if (!user.Equals(owner.User)) continue;
                                }
                            } finally { CloseHandle(token); }
                            int size=32768;
                            var path=new StringBuilder(size);
                            long birth,end,kernel,cpu;
                            if (!QueryFullProcessImageNameW(p,0,path,ref size) ||
                                !String.Equals(Path.GetFileName(path.ToString()),image,StringComparison.OrdinalIgnoreCase) ||
                                !GetProcessTimes(p,out birth,out end,out kernel,out cpu))
                                throw new InvalidOperationException("UNVERIFIED_PLAYER_PROCESS");
                            var source=new Source { Image=image, FullPath=path.ToString(), Pid=app.Id, Birth=birth };
                            size=512;
                            var family=new StringBuilder(size);
                            int rc=GetPackageFamilyName(p,ref size,family);
                            if (rc==15700) {  // APPMODEL_ERROR_NO_PACKAGE
                                source.Kind="executable"; source.AppId=image;
                            } else if (rc==0 && family.Length!=0) {
                                size=512;
                                var id=new StringBuilder(size);
                                if (GetApplicationUserModelId(p,ref size,id)!=0 ||
                                    !id.ToString().StartsWith(family.ToString()+"!",StringComparison.Ordinal) ||
                                    id.Length<=family.Length+1)
                                    throw new InvalidOperationException("UNVERIFIED_PLAYER_PROCESS");
                                source.Kind="package_aumid"; source.AppId=id.ToString();
                            } else throw new InvalidOperationException("UNVERIFIED_PLAYER_PROCESS");
                            // GetProcessTimes' exit field is undefined on a live process.
                            if (WaitForSingleObject(p,0)!=258) throw new InvalidOperationException("UNVERIFIED_PLAYER_PROCESS");
                            Source prev;
                            if (rows.TryGetValue(source.AppId,out prev)) {
                                if (source.Kind!=prev.Kind || source.Image!=prev.Image ||
                                    !String.Equals(source.FullPath,prev.FullPath,StringComparison.OrdinalIgnoreCase))
                                    throw new InvalidOperationException("AMBIGUOUS_PLAYER_IDENTITY");
                                // Multiple renderers of the same program share one transport source.
                                if (prev.Birth<source.Birth || (prev.Birth==source.Birth && prev.Pid<source.Pid)) continue;
                            }
                            rows[source.AppId]=source;
                        } finally { CloseHandle(p); }
                    }
                } finally { foreach(var app in candidates) app.Dispose(); }
            }
            return new List<Source>(rows.Values).ToArray();
        }
    }
}
'@
}

function Get-Sources($images) { [BcuMedia.Match]::Discover([string[]]$images) }
function Test-SameSource($one,$two) { $one.Same($two) }
function Test-SameSession($one,$two) { [BcuMedia.Match]::SameSession($one,$two) }
function Read-Commit { [BcuMedia.Match]::WaitForCommit() }
function Resolve-Operation($operation, $type) {
    if ($null -eq $operation) { throw 'MEDIA_CONTROL_UNAVAILABLE' }
    $task=$script:asTask.MakeGenericMethod($type).Invoke($null,@($operation))
    if (-not $task.Wait(3000)) { throw 'MEDIA_TIMEOUT' }
    $task.Result
}
function Open-Manager {
    $type=[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]
    Resolve-Operation ($type::RequestAsync()) $type
}
function Send-PlayerCommand($session, $op) {
    $operation = switch ($op) {
        'play'     { $session.TryPlayAsync() }
        'pause'    { $session.TryPauseAsync() }
        'toggle'   { $session.TryTogglePlayPauseAsync() }
        'previous' { $session.TrySkipPreviousAsync() }
        'next'     { $session.TrySkipNextAsync() }
        default    { throw 'MEDIA_CONTROL_UNAVAILABLE' }
    }
    Resolve-Operation $operation ([bool])
}
# END NATIVE MEDIA ADAPTER

function Read-Player($manager, $images) {
    $sources=@(Get-Sources $images)
    if ($sources.Count -eq 0) { throw 'PLAYER_NOT_RUNNING' }
    $match=$null
    $target=$null
    foreach ($session in $manager.GetSessions()) {
        $name=$session.SourceAppUserModelId
        if ([string]::IsNullOrWhiteSpace($name)) { throw 'MEDIA_IDENTITY_UNAVAILABLE' }
        foreach ($source in $sources) {
            if (-not [string]::Equals($name,$source.AppId,[StringComparison]::OrdinalIgnoreCase)) { continue }
            if ($null -ne $match) { throw 'AMBIGUOUS_MEDIA_SOURCE' }
            $match=$session
            $target=$source
        }
    }
    if ($null -eq $match) { throw 'NO_EXACT_MEDIA_SOURCE' }
    $playback=$match.GetPlaybackInfo()
    if ($null -eq $playback -or $null -eq $playback.Controls) { throw 'MEDIA_READ_FAILED' }
    $state=$playback.PlaybackStatus.ToString()
    $mask=0
    if ($playback.Controls.IsPlayEnabled) { $mask+=1 }
    if ($playback.Controls.IsPauseEnabled) { $mask+=2 }
    if ($playback.Controls.IsPlayPauseToggleEnabled) { $mask+=4 }
    if ($playback.Controls.IsPreviousEnabled) { $mask+=8 }
    if ($playback.Controls.IsNextEnabled) { $mask+=16 }
    return @{source=$target;session=$match;mask=$mask;state=$state}
}
function Confirm-Session($old,$new) {
    if (-not (Test-SameSource $old.source $new.source)) { throw 'PLAYER_CHANGED' }
    if (-not (Test-SameSession $old.session $new.session)) { throw 'UNSTABLE_SESSION_IDENTITY' }
}
function Confirm-State($old,$new) {
    Confirm-Session $old $new
    if ($old.mask -ne $new.mask -or $old.state -cne $new.state) { throw 'PLAYER_STATE_CHANGED' }
}
function Test-Command($snapshot,$op) {
    if ($op -eq 'play') {
        return $snapshot.state -in @('Paused','Stopped') -and ($snapshot.mask -band 1)
    }
    if ($op -eq 'pause') { return $snapshot.state -eq 'Playing' -and ($snapshot.mask -band 2) }
    $bit=@{toggle=4;previous=8;next=16}[$op]
    return $snapshot.state -in @('Paused','Playing') -and ($snapshot.mask -band $bit)
}

$attempted=$false
try {
    $request=[Console]::In.ReadLine() | ConvertFrom-Json
    $images=@($request.images)
    $op=[string]$request.op
    if ($images.Count -notin 1..8 -or $op -cnotin @('status','play','pause','previous','next','toggle')) {
        throw 'MEDIA_READ_FAILED'
    }
    foreach ($image in $images) {
        if ($image -cnotmatch '^[a-z0-9][a-z0-9_. -]{0,63}\.exe$') { throw 'MEDIA_READ_FAILED' }
    }
    Initialize-Provider
    $manager=Open-Manager
    $initial=Read-Player $manager $images
    $valid=$op -ne 'status' -and (Test-Command $initial $op)
    if ($valid) {
        $second=Read-Player $manager $images
        Confirm-State $initial $second
    }
    $clock=[Diagnostics.Stopwatch]::StartNew()
    Write-Receipt @{ok=$true;attempted=$false;image=$initial.source.Image;pid=$initial.source.Pid;
                    kind=$initial.source.Kind;mask=$initial.mask;state=$initial.state}
    if (-not $valid) { return }
    $phase=Read-Commit
    if ([string]::IsNullOrWhiteSpace($phase)) { return }
    if (($phase | ConvertFrom-Json).phase -cne 'commit') { throw 'MEDIA_EXPIRED' }
    $atCommit=Read-Player $manager $images
    Confirm-State $initial $atCommit
    if (-not (Test-Command $atCommit $op)) { throw 'MEDIA_CONTROL_UNAVAILABLE' }
    if ($clock.ElapsedMilliseconds -ge 60000) { throw 'MEDIA_EXPIRED' }
    $attempted=$true
    $accepted=Send-PlayerCommand $initial.session $op
    if ($accepted -isnot [bool] -or -not $accepted) { throw 'MEDIA_REJECTED' }
    $expected=switch ($op) {
        'play' { 'Playing' }
        'pause' { 'Paused' }
        'toggle' { if ($initial.state -eq 'Playing') { 'Paused' } else { 'Playing' } }
    }
    for ($i=0;$i -lt 11;$i++) {
        $state=$initial.session.GetPlaybackInfo().PlaybackStatus.ToString()
        if (-not $expected -or $state -ceq $expected) { break }
        Start-Sleep -Milliseconds 100
    }
    $final=Read-Player $manager $images
    Confirm-Session $initial $final
    Write-Receipt @{ok=$true;attempted=$true;accepted=$true;state=$final.state}
} catch {
    $message=$_.Exception.GetBaseException().Message
    if ($message -cnotmatch '^[A-Z_]{3,48}$') { $message='MEDIA_READ_FAILED' }
    Write-Receipt @{ok=$false;attempted=$attempted;error=$message}
}
