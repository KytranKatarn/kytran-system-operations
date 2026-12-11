param(
  [string]$OutPath = "C:\Users\Famil\kso-win\windows_host.json"
)
# KSO Windows host collector — writes one JSON snapshot the node's
# System Operations Manager merges into its overview (windows_host key).
# Install: Register-ScheduledTask "KSO Windows Host Collector" every 5 min as SYSTEM.
$ErrorActionPreference = "SilentlyContinue"

$os = Get-CimInstance Win32_OperatingSystem
$cpuLoad = (Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average
$totalGb = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
$freeGb = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
$usedPct = if ($totalGb -gt 0) { [math]::Round(100 * ($totalGb - $freeGb) / $totalGb, 1) } else { 0 }

$disks = @()
Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Used -ne $null -and $_.Free -ne $null } | ForEach-Object {
  $disks += @{
    drive = $_.Name
    total_gb = [math]::Round(($_.Used + $_.Free) / 1GB, 1)
    free_gb = [math]::Round($_.Free / 1GB, 1)
    used_pct = [math]::Round(100 * $_.Used / ($_.Used + $_.Free), 1)
  }
}

$gpus = @()
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) {
  $lines = & nvidia-smi --query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu --format=csv,noheader,nounits 2>$null
  foreach ($line in $lines) {
    $p = $line -split ",\s*"
    if ($p.Count -ge 5) {
      $gpus += @{
        name = $p[0].Trim()
        util_pct = [int]$p[1]
        mem_used_mb = [int]$p[2]
        mem_total_mb = [int]$p[3]
        temp_c = [int]$p[4]
      }
    }
  }
}

$obj = [ordered]@{
  collected_at = (Get-Date).ToUniversalTime().ToString("o")
  hostname = $env:COMPUTERNAME
  cpu_pct = [math]::Round([double]$cpuLoad, 1)
  ram = @{ total_gb = $totalGb; free_gb = $freeGb; used_pct = $usedPct }
  disks = $disks
  gpu = $gpus
  uptime_days = [math]::Round(((Get-Date) - $os.LastBootUpTime).TotalDays, 1)
}

$dir = Split-Path $OutPath -Parent
if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
$json = $obj | ConvertTo-Json -Depth 5
[System.IO.File]::WriteAllText($OutPath, $json, (New-Object System.Text.UTF8Encoding($false)))
