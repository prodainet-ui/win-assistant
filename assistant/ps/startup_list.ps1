param()
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$items = @()
$skipProps = @('PSPath', 'PSParentPath', 'PSChildName', 'PSDrive', 'PSProvider')

$regKeys = @(
    @{ Path = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'; Label = 'Реестр (HKCU Run)' },
    @{ Path = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Run'; Label = 'Реестр (HKLM Run)' },
    @{ Path = 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run'; Label = 'Реестр (HKLM WOW64 Run)' }
)

foreach ($rk in $regKeys) {
    if (-not (Test-Path -LiteralPath $rk.Path)) { continue }
    try {
        $props = Get-ItemProperty -LiteralPath $rk.Path -ErrorAction Stop
        foreach ($p in $props.PSObject.Properties) {
            if ($skipProps -contains $p.Name) { continue }
            $items += @{
                name     = $p.Name
                command  = [string]$p.Value
                location = $rk.Label
            }
        }
    } catch {
        continue
    }
}

$folders = @(
    @{ Path = [Environment]::GetFolderPath('Startup'); Label = 'Папка автозагрузки (пользователь)' },
    @{ Path = [Environment]::GetFolderPath('CommonStartup'); Label = 'Папка автозагрузки (общая)' }
)

foreach ($fd in $folders) {
    if ([string]::IsNullOrWhiteSpace($fd.Path) -or -not (Test-Path -LiteralPath $fd.Path -PathType Container)) { continue }
    $entries = Get-ChildItem -LiteralPath $fd.Path -File -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.Name.ToLowerInvariant() -ne 'desktop.ini' }
    foreach ($e in @($entries)) {
        if ($null -eq $e) { continue }
        $items += @{
            name     = $e.BaseName
            command  = $e.FullName
            location = $fd.Label
        }
    }
}

@{ items = @($items) } | ConvertTo-Json -Compress -Depth 6
