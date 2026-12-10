# Start Sentinel from the run-kit (Windows PowerShell).
#   .\run.ps1          load images if needed, start, wait until ready
#   .\run.ps1 stop     stop everything (keeps results)
#   .\run.ps1 clean    stop and delete results and images
# If scripts are blocked: powershell -ExecutionPolicy Bypass -File .\run.ps1
param([string]$Action = "start")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$Version = if (Test-Path VERSION) { (Get-Content VERSION).Trim() } else { "1.0" }
$env:SENTINEL_VERSION = $Version
$Port = if ($env:SENTINEL_PORT) { $env:SENTINEL_PORT } else { "8000" }
$Images = "sentinel-images-$Version.tar.gz"

docker info *> $null
if ($LASTEXITCODE -ne 0) { Write-Host "Docker is not running. Start Docker Desktop and try again."; exit 1 }

if ($Action -eq "stop")  { docker compose down; Write-Host "Stopped. Results are kept."; exit 0 }
if ($Action -eq "clean") {
  docker compose down -v
  docker rmi "sentinel-engine:$Version" "sentinel-streamer:$Version" "sentinel-mediamtx:$Version" 2>$null
  Write-Host "Removed containers, results and images."; exit 0
}

docker image inspect "sentinel-engine:$Version" *> $null
if ($LASTEXITCODE -ne 0) {
  if (-not (Test-Path $Images)) { Write-Host "Missing $Images in this folder."; exit 1 }
  Write-Host "Loading images from $Images (about a minute, only the first time)..."
  docker load -i $Images
}

docker compose up -d

Write-Host -NoNewline "Waiting for Sentinel to start"
for ($i = 0; $i -lt 60; $i++) {
  try {
    Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "http://localhost:$Port/health" | Out-Null
    Write-Host ""
    Write-Host "Sentinel is running."
    Write-Host "  Dashboard:  http://localhost:$Port"
    Write-Host "  API docs:   http://localhost:$Port/docs"
    Start-Process "http://localhost:$Port"
    exit 0
  } catch { Write-Host -NoNewline "."; Start-Sleep -Seconds 2 }
}
Write-Host ""
Write-Host "Sentinel did not answer on port $Port within 2 minutes. Check: docker compose logs engine"
exit 1
