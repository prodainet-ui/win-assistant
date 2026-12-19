param(
    [Parameter(Mandatory = $true)][string]$TempPath,
    [int]$OlderThanDays = 2,
    [int]$MaxItems = 2000
)
# Быстрый поиск старых файлов в %TEMP%.
# Файлы не открываются (занятость проверяется позже, в recycle_files.ps1, только для выбранных),
# обход папок — вручную через .NET: недоступные папки и ссылки (reparse points) пропускаются.
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

if (-not (Test-Path -LiteralPath $TempPath -PathType Container)) {
    @{ items = @(); skipped_locked = 0; total_count = 0; total_bytes = 0; shown_count = 0 } | ConvertTo-Json -Compress -Depth 6
    exit 0
}

$cutoff = (Get-Date).AddDays(-$OlderThanDays)
$skipMask = [System.IO.FileAttributes]::ReparsePoint -bor [System.IO.FileAttributes]::ReadOnly -bor [System.IO.FileAttributes]::System
$found = New-Object 'System.Collections.Generic.List[System.IO.FileInfo]'
$totalBytes = [long]0
$stack = New-Object 'System.Collections.Generic.Stack[System.IO.DirectoryInfo]'
$stack.Push((New-Object System.IO.DirectoryInfo($TempPath)))

while ($stack.Count -gt 0) {
    $dir = $stack.Pop()
    try {
        $entries = $dir.GetFileSystemInfos()
    } catch {
        continue  # нет доступа к папке — пропускаем
    }
    foreach ($e in $entries) {
        $attr = $e.Attributes
        if ($attr -band [System.IO.FileAttributes]::Directory) {
            if (-not ($attr -band [System.IO.FileAttributes]::ReparsePoint)) {
                $stack.Push([System.IO.DirectoryInfo]$e)
            }
            continue
        }
        if ($attr -band $skipMask) { continue }
        if ($e.LastWriteTime -ge $cutoff) { continue }
        $found.Add([System.IO.FileInfo]$e)
        $totalBytes += $e.Length
    }
}

# Сортировка по размеру (самые крупные — первыми) без медленного Sort-Object
$arr = $found.ToArray()
[long[]]$keys = New-Object 'long[]' $arr.Length
[int[]]$order = New-Object 'int[]' $arr.Length
for ($i = 0; $i -lt $arr.Length; $i++) { $keys[$i] = -[long]$arr[$i].Length; $order[$i] = $i }
[Array]::Sort($keys, $order)  # сортируем номера по размеру (оба массива простых типов)

$limit = [Math]::Min($MaxItems, $arr.Length)
$items = New-Object 'System.Collections.Generic.List[object]'
for ($i = 0; $i -lt $limit; $i++) {
    $f = $arr[$order[$i]]
    $items.Add(@{
        path       = $f.FullName
        size_bytes = [long]$f.Length
        size_mb    = [math]::Round($f.Length / 1MB, 2)
        modified   = $f.LastWriteTime.ToString('yyyy-MM-dd HH:mm')
    })
}

@{
    items          = @($items)
    skipped_locked = 0
    total_count    = $arr.Length
    total_bytes    = $totalBytes
    shown_count    = $limit
} | ConvertTo-Json -Compress -Depth 6
