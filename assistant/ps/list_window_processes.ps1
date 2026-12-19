param()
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
    @{ items = @() } | ConvertTo-Json -Compress -Depth 6
    exit 0
}

$req = $raw | ConvertFrom-Json
$targetNames = @($req.names | Where-Object { $null -ne $_ } | ForEach-Object { ([string]$_).Trim().ToLowerInvariant() })
$protectedSet = New-Object 'System.Collections.Generic.HashSet[string]'
foreach ($pn in @($req.protected)) {
    if ($null -ne $pn) {
        $null = $protectedSet.Add(([string]$pn).Trim().ToLowerInvariant())
    }
}

$mySid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$exactMatches = @()
$substrMatches = @()

foreach ($proc in Get-Process) {
    try {
        if ($proc.Id -eq $PID) { continue }
        if ($proc.MainWindowHandle -eq [IntPtr]::Zero) { continue }

        $lowName = $proc.ProcessName.ToLowerInvariant()
        if ($protectedSet.Contains($lowName)) { continue }

        $sid = [WinProcOwner]::GetOwnerSid($proc.Handle)
        if ([string]::IsNullOrEmpty($sid) -or $sid -ne $mySid) { continue }

        $matchedExact = $false
        $matchedSub = $false
        foreach ($tn in $targetNames) {
            if ($lowName -eq $tn) {
                $matchedExact = $true
                break
            }
            if ($tn.Length -ge 2 -and ($lowName.Contains($tn) -or ($proc.MainWindowTitle -and $proc.MainWindowTitle.ToLowerInvariant().Contains($tn)))) {
                $matchedSub = $true
            }
        }

        if ($matchedExact -or $matchedSub) {
            $entry = @{
                pid       = [int]$proc.Id
                name      = $proc.ProcessName
                title     = [string]$proc.MainWindowTitle
                memory_mb = [math]::Round($proc.WorkingSet64 / 1MB, 1)
            }
            if ($matchedExact) {
                $exactMatches += $entry
            } else {
                $substrMatches += $entry
            }
        }
    } catch {
        continue
    }
}

$items = if ($exactMatches.Count -gt 0) { $exactMatches } else { $substrMatches }
@{ items = @($items) } | ConvertTo-Json -Compress -Depth 6
