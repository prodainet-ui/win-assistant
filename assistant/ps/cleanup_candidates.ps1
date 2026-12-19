param(
    [string]$TempPath = '',
    [string]$DownloadsPath = '',
    [string]$GradleCachePath = '',
    [int]$IncludeRecycleBin = 1
)
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

# Быстрый обход папки через .NET: недоступные папки и ссылки (reparse points) пропускаются
function Get-FolderTotals {
    param([string]$FolderPath)
    $count = 0
    $bytes = [long]0
    $stack = New-Object 'System.Collections.Generic.Stack[System.IO.DirectoryInfo]'
    $stack.Push((New-Object System.IO.DirectoryInfo($FolderPath)))
    while ($stack.Count -gt 0) {
        $dir = $stack.Pop()
        try { $entries = $dir.GetFileSystemInfos() } catch { continue }
        foreach ($e in $entries) {
            $attr = $e.Attributes
            if ($attr -band [System.IO.FileAttributes]::ReparsePoint) { continue }
            if ($attr -band [System.IO.FileAttributes]::Directory) { $stack.Push([System.IO.DirectoryInfo]$e); continue }
            $count++
            $bytes += $e.Length
        }
    }
    return @($count, $bytes)
}

function Measure-FolderInfo {
    param([string]$Category, [string]$FolderPath)
    if ([string]::IsNullOrWhiteSpace($FolderPath) -or -not (Test-Path -LiteralPath $FolderPath -PathType Container)) {
        return @{
            category    = $Category
            path        = $FolderPath
            files_count = 0
            size_bytes  = [long]0
            size_mb     = 0.0
        }
    }
    $t = Get-FolderTotals -FolderPath $FolderPath
    $count = [int]$t[0]
    $bytes = [long]$t[1]
    return @{
        category    = $Category
        path        = $FolderPath
        files_count = $count
        size_bytes  = $bytes
        size_mb     = [math]::Round($bytes / 1MB, 2)
    }
}

$items = @()
if (-not [string]::IsNullOrWhiteSpace($TempPath)) {
    $items += Measure-FolderInfo -Category 'Временные файлы (%TEMP%)' -FolderPath $TempPath
}
if (-not [string]::IsNullOrWhiteSpace($DownloadsPath)) {
    $items += Measure-FolderInfo -Category 'Загрузки' -FolderPath $DownloadsPath
}
if (-not [string]::IsNullOrWhiteSpace($GradleCachePath)) {
    $items += Measure-FolderInfo -Category 'Кэш Gradle' -FolderPath $GradleCachePath
}

if ($IncludeRecycleBin -eq 1) {
    $rbCount = 0
    $rbBytes = [long]0
    try {
        $shell = New-Object -ComObject Shell.Application
        $rb = $shell.NameSpace(0xA)
        if ($null -ne $rb) {
            foreach ($entry in @($rb.Items())) {
                if ($null -eq $entry) { continue }
                $rbCount++
                try {
                    if (-not $entry.IsFolder) {
                        $rbBytes += [long]$entry.Size
                    } elseif (Test-Path -LiteralPath $entry.Path -PathType Container) {
                        $sub = Get-FolderTotals -FolderPath $entry.Path
                        $rbBytes += [long]$sub[1]
                    }
                } catch {
                    # Пропускаем недоступный элемент корзины
                }
            }
        }
    } catch {
        # Корзина недоступна в текущем контексте
    }
    $items += @{
        category    = 'Корзина'
        path        = 'shell:RecycleBinFolder'
        files_count = $rbCount
        size_bytes  = $rbBytes
        size_mb     = [math]::Round($rbBytes / 1MB, 2)
    }
}

@{ items = @($items) } | ConvertTo-Json -Compress -Depth 6
