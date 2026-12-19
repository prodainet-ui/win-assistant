param(
    [string]$JavaHome = ''
)
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Security.Principal;

public static class WinProcOwner {
    [DllImport("advapi32.dll", SetLastError = true)]
    static extern bool OpenProcessToken(IntPtr ProcessHandle, uint DesiredAccess, out IntPtr TokenHandle);

    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr h);

    public static string GetOwnerSid(IntPtr procHandle) {
        IntPtr tok = IntPtr.Zero;
        if (!OpenProcessToken(procHandle, 0x0008, out tok)) {
            return null;
        }
        try {
            using (var id = new WindowsIdentity(tok)) {
                return id.User != null ? id.User.Value : null;
            }
        } catch {
            return null;
        } finally {
            if (tok != IntPtr.Zero) CloseHandle(tok);
        }
    }
}
'@

$mySid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value

# ADB
$adbCmd = Get-Command adb -ErrorAction SilentlyContinue
$adbAvailable = $null -ne $adbCmd
$adbPids = @()
foreach ($ap in @(Get-Process -Name adb -ErrorAction SilentlyContinue)) {
    if ($null -eq $ap) { continue }
    try {
        $sid = [WinProcOwner]::GetOwnerSid($ap.Handle)
        if ($sid -eq $mySid) {
            $adbPids += [int]$ap.Id
        }
    } catch { continue }
}

# GradleDaemon (через jps из JAVA_HOME и/или Win32_Process)
$daemonMap = @{}

$jpsExe = $null
if (-not [string]::IsNullOrWhiteSpace($JavaHome)) {
    $candidate = Join-Path $JavaHome 'bin\jps.exe'
    if (Test-Path -LiteralPath $candidate -PathType Leaf) {
        $jpsExe = $candidate
    }
}
if ($null -eq $jpsExe) {
    $jpsCmd = Get-Command jps -ErrorAction SilentlyContinue
    if ($null -ne $jpsCmd) { $jpsExe = $jpsCmd.Source }
}

if ($null -ne $jpsExe) {
    try {
        $jpsLines = & $jpsExe -l 2>$null
        foreach ($line in @($jpsLines)) {
            if ([string]$line -match '^\s*(\d+)\s+(.*GradleDaemon.*)$') {
                $jpid = [int]$matches[1]
                $daemonMap[$jpid] = $matches[2].Trim()
            }
        }
    } catch {}
}

try {
    $cimProcs = Get-CimInstance Win32_Process -Filter "Name = 'java.exe'" -ErrorAction SilentlyContinue
    foreach ($cp in @($cimProcs)) {
        if ($null -eq $cp) { continue }
        if ($cp.CommandLine -and $cp.CommandLine -match 'GradleDaemon') {
            $cpid = [int]$cp.ProcessId
            if (-not $daemonMap.ContainsKey($cpid)) {
                $daemonMap[$cpid] = 'GradleDaemon'
            }
        }
    }
} catch {}

$gradleDaemons = @()
foreach ($gpid in $daemonMap.Keys) {
    try {
        $gp = Get-Process -Id $gpid -ErrorAction Stop
        if ($gp.ProcessName.ToLowerInvariant() -ne 'java') { continue }
        $sid = [WinProcOwner]::GetOwnerSid($gp.Handle)
        if ($sid -ne $mySid) { continue }
        $gradleDaemons += @{
            pid       = $gpid
            memory_mb = [math]::Round($gp.WorkingSet64 / 1MB, 1)
            detail    = $daemonMap[$gpid]
        }
    } catch { continue }
}

@{
    adb_available  = $adbAvailable
    adb_pids       = @($adbPids)
    gradle_daemons = @($gradleDaemons)
} | ConvertTo-Json -Compress -Depth 6
