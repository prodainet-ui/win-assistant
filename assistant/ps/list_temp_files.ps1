param(
    [Parameter(Mandatory = $true)][string]$TempPath,
    [int]$OlderThanDays = 2
)
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

if (-not (Test-Path -LiteralPath $TempPath -PathType Container)) {
    @{ items = @(); skipped_locked = 0 } | ConvertTo-Json -Compress -Depth 6
    exit 0
}

$cutoff = (Get-Date).AddDays(-$OlderThanDays)
$skippedLocked = 0
$items = @()

$files = Get-ChildItem -LiteralPath $TempPath -File -Recurse -Force -ErrorAction SilentlyContinue |
    Where-Object {
        $_.LastWriteTime -lt $cutoff -and
        -not ($_.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -and
        -not ($_.Attributes -band [System.IO.FileAttributes]::ReadOnly) -and
        -not ($_.Attributes -band [System.IO.FileAttributes]::System)
    } |
    Sort-Object Length -Descending

foreach ($f in @($files)) {
    if ($null -eq $f) { continue }
    $locked = $false
    try {
        $fs = [System.IO.File]::Open(
            $f.FullName,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::ReadWrite,
            [System.IO.FileShare]::None
        )
        $fs.Dispose()
    } catch {
        $locked = $true
    }
    if ($locked) {
        $skippedLocked++
        continue
    }
    $items += @{
        path       = $f.FullName
        size_bytes = [long]$f.Length
        size_mb    = [math]::Round($f.Length / 1MB, 2)
        modified   = $f.LastWriteTime.ToString('yyyy-MM-dd HH:mm')
    }
}

@{ items = @($items); skipped_locked = $skippedLocked } | ConvertTo-Json -Compress -Depth 6
