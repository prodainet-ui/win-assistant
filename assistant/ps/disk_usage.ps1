param()
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding  = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$items = @()
foreach ($d in [System.IO.DriveInfo]::GetDrives()) {
    if (-not $d.IsReady) { continue }
    $total = [double]$d.TotalSize
    $free = [double]$d.AvailableFreeSpace
    $used = $total - $free
    $freePct = if ($total -gt 0) { [math]::Round(($free / $total) * 100.0, 1) } else { 0.0 }
    $items += @{
        drive        = $d.Name
        label        = $d.VolumeLabel
        format       = $d.DriveFormat
        total_gb     = [math]::Round($total / 1GB, 2)
        used_gb      = [math]::Round($used / 1GB, 2)
        free_gb      = [math]::Round($free / 1GB, 2)
        free_percent = $freePct
    }
}

@{ items = @($items) } | ConvertTo-Json -Compress -Depth 6
