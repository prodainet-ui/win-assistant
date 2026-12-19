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

$files = Get-ChildItem -LiteralPath $Root -File -Recurse -Force -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Length -ge $MinBytes -and ($null -eq $cutoff -or $_.LastWriteTime -ge $cutoff)
    } |
    Sort-Object Length -Descending |
    Select-Object -First $Limit

$items = @()
foreach ($f in @($files)) {
    if ($null -eq $f) { continue }
    $items += @{
        path       = $f.FullName
        size_bytes = [long]$f.Length
        size_mb    = [math]::Round($f.Length / 1MB, 2)
        modified   = $f.LastWriteTime.ToString('yyyy-MM-dd HH:mm')
    }
}

@{ items = @($items) } | ConvertTo-Json -Compress -Depth 6
