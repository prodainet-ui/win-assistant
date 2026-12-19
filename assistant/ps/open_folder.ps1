param(
    [Parameter(Mandatory = $true)][string]$Path
)
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

if (-not (Test-Path -LiteralPath $Path -PathType Container)) {
    throw "Папка не найдена: $Path"
}

Start-Process -FilePath 'explorer.exe' -ArgumentList @($Path) | Out-Null
@{ opened = $Path } | ConvertTo-Json -Compress -Depth 4
