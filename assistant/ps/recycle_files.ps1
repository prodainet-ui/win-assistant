param(
    [Parameter(Mandatory = $true)][string]$AllowedRoot
)
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

if ([string]::IsNullOrWhiteSpace($AllowedRoot) -or -not (Test-Path -LiteralPath $AllowedRoot -PathType Container)) {
    throw "Разрешённая папка AllowedRoot не найдена: $AllowedRoot"
}
$rootNoSlash = [System.IO.Path]::GetFullPath($AllowedRoot).TrimEnd('\', '/')
$rootFull = $rootNoSlash + [System.IO.Path]::DirectorySeparatorChar

Add-Type -AssemblyName Microsoft.VisualBasic

$raw = [Console]::In.ReadToEnd()
if ([string]::IsNullOrWhiteSpace($raw)) {
    @{
        deleted       = @()
        skipped       = @()
        deleted_count = 0
        skipped_count = 0
        deleted_bytes = [long]0
    } | ConvertTo-Json -Compress -Depth 6
    exit 0
}

$parsed = $raw | ConvertFrom-Json
$deleted = @()
$skipped = @()
$deletedBytes = [long]0

foreach ($pathItem in @($parsed)) {
    if ($null -eq $pathItem) { continue }
    $path = [string]$pathItem
    if ([string]::IsNullOrWhiteSpace($path)) { continue }

    try {
        $fullPath = [System.IO.Path]::GetFullPath($path)
    } catch {
        $skipped += @{ path = $path; reason = 'Некорректный путь' }
        continue
    }

    if (-not $fullPath.StartsWith($rootFull, [System.StringComparison]::OrdinalIgnoreCase)) {
        $skipped += @{ path = $path; reason = "Путь вне разрешённой папки ($AllowedRoot)" }
        continue
    }

    # Проверка родительских каталогов на ReparsePoint (симлинки/junction)
    $hasReparseParent = $false
    try {
        $parentPath = [System.IO.Path]::GetDirectoryName($fullPath)
        $dir = if ($parentPath) { [System.IO.DirectoryInfo]::new($parentPath) } else { $null }
        while ($null -ne $dir -and $dir.FullName.TrimEnd('\', '/').Length -ge $rootNoSlash.Length) {
            if ($dir.Exists -and ($dir.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
                $hasReparseParent = $true
                break
            }
            $dir = $dir.Parent
        }
    } catch {
        $skipped += @{ path = $path; reason = $_.Exception.Message }
        continue
    }
    if ($hasReparseParent) {
        $skipped += @{ path = $path; reason = 'Обнаружена симлинк/junction-папка' }
        continue
    }

    try {
        if (-not [System.IO.File]::Exists($fullPath)) {
            $skipped += @{ path = $fullPath; reason = 'Файл не найден' }
            continue
        }
        $attr = [System.IO.File]::GetAttributes($fullPath)
        if (($attr -band [System.IO.FileAttributes]::Directory) -or
            ($attr -band [System.IO.FileAttributes]::ReparsePoint)) {
            $skipped += @{ path = $fullPath; reason = 'Пропущен: не обычный файл' }
            continue
        }
        if (($attr -band [System.IO.FileAttributes]::ReadOnly) -or
            ($attr -band [System.IO.FileAttributes]::System)) {
            $skipped += @{ path = $fullPath; reason = 'Защищён атрибутом ReadOnly/System' }
            continue
        }
        $len = [long](New-Object System.IO.FileInfo($fullPath)).Length
    } catch {
        $skipped += @{ path = $fullPath; reason = $_.Exception.Message }
        continue
    }

    # Проверка блокировки до вызова DeleteFile, чтобы исключить диалоги ОС
    $locked = $false
    try {
        $fs = [System.IO.File]::Open(
            $fullPath,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::ReadWrite,
            [System.IO.FileShare]::None
        )
        $fs.Dispose()
    } catch {
        $locked = $true
    }
    if ($locked) {
        $skipped += @{ path = $fullPath; reason = 'Файл занят другим процессом' }
        continue
    }

    try {
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile(
            $fullPath,
            [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs,
            [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin,
            [Microsoft.VisualBasic.FileIO.UICancelOption]::ThrowException
        )
        $deleted += @{ path = $fullPath; size_bytes = $len }
        $deletedBytes += $len
    } catch {
        $skipped += @{ path = $fullPath; reason = $_.Exception.Message }
    }
}

@{
    deleted       = @($deleted)
    skipped       = @($skipped)
    deleted_count = $deleted.Count
    skipped_count = $skipped.Count
    deleted_bytes = $deletedBytes
} | ConvertTo-Json -Compress -Depth 6
