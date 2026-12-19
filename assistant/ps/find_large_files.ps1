param(
    [Parameter(Mandatory = $true)][string]$Root,
    [long]$MinBytes = 104857600,
    [int]$Days = 0,
    [int]$Limit = 20
)
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

if (-not (Test-Path -LiteralPath $Root -PathType Container)) {
    @{ items = @() } | ConvertTo-Json -Compress -Depth 6
    exit 0
}

$cutoff = $null
if ($Days -gt 0) {
    $cutoff = (Get-Date).AddDays(-$Days)
}

# Быстрый обход через .NET: недоступные папки и ссылки (reparse points) пропускаются
$found = New-Object System.Collections.ArrayList
$stack = New-Object System.Collections.Stack
$stack.Push([System.IO.DirectoryInfo]::new($Root))
while ($stack.Count -gt 0) {
    $dir = $stack.Pop()
    try { $entries = $dir.GetFileSystemInfos() } catch { continue }
    foreach ($e in $entries) {
        $attr = $e.Attributes
        if ($attr -band [System.IO.FileAttributes]::ReparsePoint) { continue }
        if ($attr -band [System.IO.FileAttributes]::Directory) { $stack.Push($e); continue }
        if ($e.Length -lt $MinBytes) { continue }
        if ($null -ne $cutoff -and $e.LastWriteTime -lt $cutoff) { continue }
        [void]$found.Add($e)
    }
}

$arr = @($found | Sort-Object -Property Length -Descending)

$items = New-Object System.Collections.ArrayList
$n = [Math]::Min($Limit, $arr.Length)
for ($i = 0; $i -lt $n; $i++) {
    $f = $arr[$i]
    [void]$items.Add(@{
        path       = $f.FullName
        size_bytes = [long]$f.Length
        size_mb    = [math]::Round($f.Length / 1MB, 2)
        modified   = $f.LastWriteTime.ToString('yyyy-MM-dd HH:mm')
    })
}

@{ items = @($items) } | ConvertTo-Json -Compress -Depth 6
