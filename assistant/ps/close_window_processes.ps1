param(
    [ValidateSet('soft', 'force')][string]$Mode = 'soft'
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
    @{ closed = @(); still_running = @(); skipped = @() } | ConvertTo-Json -Compress -Depth 6
    exit 0
}

$req = $raw | ConvertFrom-Json
$protectedSet = New-Object 'System.Collections.Generic.HashSet[string]'
foreach ($pn in @($req.protected)) {
    if ($null -ne $pn) {
        $null = $protectedSet.Add(([string]$pn).Trim().ToLowerInvariant())
    }
}

$mySid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$closed = @()
$stillRunning = @()
$skipped = @()
$pendingSoft = @()

foreach ($t in @($req.targets)) {
    if ($null -eq $t) { continue }
    $targetPid = [int]$t.pid
    $expectedName = ([string]$t.name).Trim().ToLowerInvariant()

    if ($protectedSet.Contains($expectedName)) {
        $skipped += @{ pid = $targetPid; name = [string]$t.name; reason = 'Системный процесс защищён' }
        continue
    }
    if ($targetPid -eq $PID) {
        $skipped += @{ pid = $targetPid; name = [string]$t.name; reason = 'Текущий процесс защищён' }
        continue
    }

    try {
        $proc = Get-Process -Id $targetPid -ErrorAction Stop
    } catch {
        $closed += @{ pid = $targetPid; name = [string]$t.name; title = '' }
        continue
    }

    $liveLow = $proc.ProcessName.ToLowerInvariant()
    if ($protectedSet.Contains($liveLow)) {
        $skipped += @{ pid = $targetPid; name = $proc.ProcessName; reason = 'Системный процесс защищён' }
        continue
    }
    if ($liveLow -ne $expectedName) {
        $skipped += @{ pid = $targetPid; name = $proc.ProcessName; reason = 'PID уже занят другим процессом' }
        continue
    }

    try {
        $sid = [WinProcOwner]::GetOwnerSid($proc.Handle)
    } catch {
        $sid = $null
    }
    if ([string]::IsNullOrEmpty($sid) -or $sid -ne $mySid) {
        $skipped += @{ pid = $targetPid; name = $proc.ProcessName; reason = 'Процесс другого пользователя' }
        continue
    }

    if ($Mode -eq 'soft') {
        if ($proc.MainWindowHandle -eq [IntPtr]::Zero) {
            $skipped += @{ pid = $targetPid; name = $proc.ProcessName; reason = 'У процесса нет главного окна' }
            continue
        }
        try {
            $null = $proc.CloseMainWindow()
            $pendingSoft += @{ proc = $proc; pid = $targetPid; name = $proc.ProcessName; title = [string]$proc.MainWindowTitle }
        } catch {
            $skipped += @{ pid = $targetPid; name = $proc.ProcessName; reason = $_.Exception.Message }
        }
    } else {
        try {
            Stop-Process -Id $targetPid -Force -ErrorAction Stop
            $closed += @{ pid = $targetPid; name = $proc.ProcessName; title = [string]$proc.MainWindowTitle }
        } catch {
            $skipped += @{ pid = $targetPid; name = $proc.ProcessName; reason = $_.Exception.Message }
        }
    }
}

if ($Mode -eq 'soft' -and $pendingSoft.Count -gt 0) {
    $deadline = (Get-Date).AddMilliseconds(2500)
    foreach ($item in $pendingSoft) {
        $remaining = [int][math]::Max(100, ($deadline - (Get-Date)).TotalMilliseconds)
        try {
            if ($item.proc.WaitForExit($remaining)) {
                $closed += @{ pid = $item.pid; name = $item.name; title = $item.title }
            } else {
                $stillRunning += @{ pid = $item.pid; name = $item.name; title = $item.title }
            }
        } catch {
            $closed += @{ pid = $item.pid; name = $item.name; title = $item.title }
        }
    }
}

@{
    closed        = @($closed)
    still_running = @($stillRunning)
    skipped       = @($skipped)
} | ConvertTo-Json -Compress -Depth 6
