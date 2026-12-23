<#
.SYNOPSIS
MedNav one-command local start / health check (Windows PowerShell 5.1+).

.EXAMPLE
.\scripts\start_mednav.ps1 -Check
  Prints port and endpoint status only; starts nothing.

.EXAMPLE
.\scripts\start_mednav.ps1 -Start
  Starts backend (127.0.0.1:8000) and frontend production server (:3000) if the ports are free.

.EXAMPLE
.\scripts\start_mednav.ps1 -Start -Dev -WithHapi
  Starts frontend in dev mode and brings up HAPI via docker compose (port 8080).

.NOTES
Requires an existing backend/.venv (pip install -r backend/requirements-dev.txt) and
frontend/node_modules (npm install). HAPI/PostgreSQL/LM Studio must be available;
see README.md for setup. Docker/WSL may be blocked in sandboxed environments —
use the Maven HAPI fallback documented in README step 3.
#>
param(
  [switch]$Check,
  [switch]$Start,
  [switch]$Dev,
  [switch]$WithHapi,
  [int]$HapiPort = 8082,
  [string]$RepoRoot = (Split-Path -Parent $PSScriptRoot)
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

function Test-Port {
  param([int]$Port)
  return [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

function Get-UrlStatus {
  param([string]$Url)
  try {
    $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
    return "$($response.StatusCode)"
  } catch {
    return "DOWN ($($_.Exception.Message))"
  }
}

function Start-ProcessChecked {
  param([string]$FilePath, [string[]]$Arguments, [string]$WorkingDirectory, [string]$Label)
  $command = Get-Command $FilePath -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $command) { throw "Missing executable for $Label : $FilePath" }
  $proc = Start-Process -FilePath $command.Source -ArgumentList $Arguments -WorkingDirectory $WorkingDirectory -WindowStyle Hidden -PassThru
  Write-Host "Started $Label (PID $($proc.Id))"
}

$backendPort = 8000
$frontendPort = 3000
$backendUrl = "http://127.0.0.1:$backendPort"
$frontendUrl = "http://127.0.0.1:$frontendPort"
$fhirUrl = "http://127.0.0.1:$HapiPort/fhir/metadata"

Write-Host "MedNav local services (repo: $RepoRoot)"
Write-Host ("  backend  {0}:{1} listen={2} health={3}" -f "127.0.0.1", $backendPort, (Test-Port $backendPort), (Get-UrlStatus "$backendUrl/api/health"))
Write-Host ("  frontend {0}:{1} listen={2} status={3}" -f "127.0.0.1", $frontendPort, (Test-Port $frontendPort), (Get-UrlStatus $frontendUrl))
Write-Host ("  HAPI     {0}:{1} listen={2} metadata={3}" -f "127.0.0.1", $HapiPort, (Test-Port $HapiPort), (Get-UrlStatus $fhirUrl))
Write-Host ("  LM Studio 127.0.0.1:1234 listen={0}" -f (Test-Port 1234))
Write-Host ("  PostgreSQL 127.0.0.1:5432 listen={0}" -f (Test-Port 5432))

if ($Check -or -not $Start) {
  if ($Check) { Write-Host "Check complete; nothing started." }
  else { Write-Host "Use -Start to launch services, -Check for status only." }
  return
}

$python = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }

if ($WithHapi) {
  if (-not (Test-Port 8080)) {
    Write-Host "Starting HAPI via docker compose on 8080..."
    Push-Location $RepoRoot
    try { docker compose up -d hapi-fhir } finally { Pop-Location }
  } else {
    Write-Host "Port 8080 already listening; skipping docker compose."
  }
}

if (-not (Test-Port $backendPort)) {
  Start-ProcessChecked -FilePath $python -Arguments @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$backendPort") -WorkingDirectory (Join-Path $RepoRoot "backend") -Label "MedNav backend"
} else {
  Write-Host "Backend already listening on $backendPort; skipping."
}

if (-not (Test-Port $frontendPort)) {
  $built = Test-Path (Join-Path $RepoRoot "frontend\.next\BUILD_ID")
  if (-not $Dev -and -not $built) { throw "The web app is not built. Run: npm --prefix frontend run build (or use -Dev)" }
  $npmScript = if ($Dev) { "dev" } else { "start" }
  Start-ProcessChecked -FilePath "npm.cmd" -Arguments @("run", $npmScript) -WorkingDirectory (Join-Path $RepoRoot "frontend") -Label "MedNav frontend ($npmScript)"
} else {
  Write-Host "Frontend already listening on $frontendPort; skipping."
}

Write-Host "Start requests issued. Run with -Check after a few seconds to verify endpoints."
