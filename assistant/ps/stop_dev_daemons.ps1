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

$raw = [Console]::In.ReadToEnd()
if ([string]::IsNullOrWhiteSpace($raw)) {
    @{ report = @() } | ConvertTo-Json -Compress -Depth 6
    exit 0
}

$req = $raw | ConvertFrom-Json
if (-not [string]::IsNullOrWhiteSpace($JavaHome) -and (Test-Path -LiteralPath $JavaHome -PathType Container)) {
    $env:JAVA_HOME = $JavaHome
}

$mySid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$report = @()

foreach ($gwRaw in @($req.gradlew_paths)) {
    if ($null -eq $gwRaw) { continue }
    $gw = [string]$gwRaw
    $leaf = [System.IO.Path]::GetFileName($gw)
    if ($leaf.ToLowerInvariant() -ne 'gradlew.bat' -or -not (Test-Path -LiteralPath $gw -PathType Leaf)) {
        $report += @{ target = $gw; status = 'skipped'; message = 'Файл gradlew.bat не найден' }
        continue
    }
    $projDir = [System.IO.Path]::GetDirectoryName($gw)
    try {
        Push-Location -LiteralPath $projDir
        try {
            $out = & $gw --stop 2>&1 | Out-String
            $report += @{ target = $projDir; status = 'ok'; message = ($out.Trim() -replace '\r?\n', ' ') }
        } finally {
            Pop-Location
        }
    } catch {
        $report += @{ target = $projDir; status = 'error'; message = $_.Exception.Message }
    }
}

if ([bool]$req.stop_adb) {
    $adbCmd = Get-Command adb -ErrorAction SilentlyContinue
    if ($null -ne $adbCmd) {
        try {
            $out = & $adbCmd.Source kill-server 2>&1 | Out-String
            $report += @{ target = 'adb kill-server'; status = 'ok'; message = ($out.Trim() -replace '\r?\n', ' ') }
        } catch {
            $report += @{ target = 'adb kill-server'; status = 'error'; message = $_.Exception.Message }
        }
    }
    foreach ($ap in @(Get-Process -Name adb -ErrorAction SilentlyContinue)) {
        if ($null -eq $ap) { continue }
        try {
            $sid = [WinProcOwner]::GetOwnerSid($ap.Handle)
            if ($sid -eq $mySid) {
                Stop-Process -Id $ap.Id -Force -ErrorAction Stop
                $report += @{ target = "adb.exe (PID $($ap.Id))"; status = 'ok'; message = 'Завершён' }
            }
        } catch {
            $report += @{ target = "adb.exe (PID $($ap.Id))"; status = 'error'; message = $_.Exception.Message }
        }
    }
}

foreach ($gpidRaw in @($req.gradle_pids)) {
    if ($null -eq $gpidRaw) { continue }
    $gpid = [int]$gpidRaw
    try {
        $gp = Get-Process -Id $gpid -ErrorAction Stop
        if ($gp.ProcessName.ToLowerInvariant() -ne 'java') {
            $report += @{ target = "PID $gpid"; status = 'skipped'; message = 'Процесс не является java.exe' }
            continue
        }
        $sid = [WinProcOwner]::GetOwnerSid($gp.Handle)
        if ($sid -ne $mySid) {
            $report += @{ target = "PID $gpid"; status = 'skipped'; message = 'Процесс другого пользователя' }
            continue
        }
        Stop-Process -Id $gpid -Force -ErrorAction Stop
        $report += @{ target = "GradleDaemon (PID $gpid)"; status = 'ok'; message = 'Остановлен' }
    } catch {
        $report += @{ target = "GradleDaemon (PID $gpid)"; status = 'skipped'; message = 'Процесс уже завершён или недоступен' }
    }
}

@{ report = @($report) } | ConvertTo-Json -Compress -Depth 6
