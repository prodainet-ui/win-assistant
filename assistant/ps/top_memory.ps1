param(
    [int]$Limit = 10
)
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$procs = Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First $Limit
$items = @()
foreach ($p in @($procs)) {
    if ($null -eq $p) { continue }
    $items += @{
        name      = $p.ProcessName
        memory_mb = [math]::Round($p.WorkingSet64 / 1MB, 1)
        pid       = [int]$p.Id
    }
}

@{ items = @($items) } | ConvertTo-Json -Compress -Depth 6
