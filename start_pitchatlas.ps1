<#
.SYNOPSIS
    One-click PitchAtlas launcher: FastAPI artifact API on :8000 and Next.js app on :3000.

.DESCRIPTION
    Checks that ports 8000 and 3000 are free, launches the FastAPI service with
    `python -m uvicorn app.api:app --host 127.0.0.1 --port 8000`, polls
    http://127.0.0.1:8000/health until it responds, then starts the Next.js app
    from frontend/ on port 3000. Pass -Webpack to force `next dev --webpack`.
#>
[CmdletBinding()]
param(
    [switch]$Webpack
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$ApiPort = 8000
$WebPort = 3000
$ApiHealth = "http://127.0.0.1:$ApiPort/health"

function Test-PortInUse {
    param([int]$Port)
    try {
        $listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
        foreach ($endpoint in $listeners) {
            if ($endpoint.Port -eq $Port) { return $true }
        }
        return $false
    } catch {
        return $false
    }
}

foreach ($port in @($ApiPort, $WebPort)) {
    if (Test-PortInUse -Port $port) {
        Write-Host "[PitchAtlas] Port $port is already in use. Stop the process listening on port $port and re-run." -ForegroundColor Red
        exit 1
    }
}
Write-Host "[PitchAtlas] Ports $ApiPort and $WebPort are free."

$apiOut = Join-Path $env:TEMP "pitchatlas-api.log"
$apiErr = Join-Path $env:TEMP "pitchatlas-api.err.log"
Write-Host "[PitchAtlas] Starting FastAPI: python -m uvicorn app.api:app --host 127.0.0.1 --port $ApiPort"
$apiProc = Start-Process -FilePath "python" `
    -ArgumentList @("-m", "uvicorn", "app.api:app", "--host", "127.0.0.1", "--port", "$ApiPort") `
    -WorkingDirectory $Root -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput $apiOut -RedirectStandardError $apiErr

$ready = $false
for ($attempt = 1; $attempt -le 60; $attempt++) {
    if ($apiProc.HasExited) { break }
    try {
        $response = Invoke-WebRequest -Uri $ApiHealth -UseBasicParsing -TimeoutSec 2
        if ($response.StatusCode -eq 200) {
            $ready = $true
            break
        }
    } catch {
        # Service still booting; keep polling until the deadline.
    }
    Start-Sleep -Seconds 1
}

if (-not $ready) {
    Write-Host "[PitchAtlas] FastAPI did not become healthy at $ApiHealth." -ForegroundColor Red
    if (Test-Path $apiErr) {
        Get-Content $apiErr -Tail 25 | ForEach-Object { Write-Host "  $_" }
    }
    if ($apiProc -and -not $apiProc.HasExited) {
        Stop-Process -Id $apiProc.Id -Force -ErrorAction SilentlyContinue
    }
    exit 1
}
Write-Host "[PitchAtlas] FastAPI is healthy at $ApiHealth"

$frontend = Join-Path $Root "frontend"
if (-not (Test-Path (Join-Path $frontend "node_modules"))) {
    Write-Host "[PitchAtlas] Installing frontend dependencies with npm install..."
    Push-Location $frontend
    try {
        & npm install
        if ($LASTEXITCODE -ne 0) { throw "npm install failed with exit code $LASTEXITCODE" }
    } finally {
        Pop-Location
    }
}

$nextArgs = @("next", "dev")
if ($Webpack) { $nextArgs += "--webpack" }
$nextArgs += @("-p", "$WebPort")
Write-Host "[PitchAtlas] Starting Next.js: npx $($nextArgs -join ' ')"
Push-Location $frontend
try {
    & npx @nextArgs
} finally {
    Pop-Location
    if ($apiProc -and -not $apiProc.HasExited) {
        Write-Host "[PitchAtlas] Stopping FastAPI (PID $($apiProc.Id))."
        Stop-Process -Id $apiProc.Id -Force -ErrorAction SilentlyContinue
    }
}
