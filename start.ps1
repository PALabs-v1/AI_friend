# ==============================================================================
#  AI Friend — Windows PowerShell Mesh Launcher
#  Usage: .\start.ps1 [-Mode full|light|heavy] [-Vision]
# ==============================================================================

[CmdletBinding()]
param (
    [ValidateSet("full", "light", "heavy")]
    [string]$Mode = "full",
    [switch]$Vision
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

Write-Host "==> Starting AI Friend on Windows (Mode: $Mode)" -ForegroundColor Cyan

# 1. Check .env
if (-not (Test-Path ".env")) {
    Write-Error ".env not found at repo root. Copy .env.example to .env first."
    exit 1
}

# The backend now refuses requests when no access key is configured, and the
# frontend's server-side proxy needs the same key (ANI-12). Generate one into
# .env on first launch so a fresh checkout still starts with no manual step.
$EnvLines = Get-Content ".env"
$KeyLine = $EnvLines | Where-Object { $_ -match '^BACKEND_ACCESS_KEY=' } | Select-Object -First 1
if (-not $KeyLine -or $KeyLine -match '^BACKEND_ACCESS_KEY=\s*$') {
    $Bytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($Bytes)
    $NewKey = -join ($Bytes | ForEach-Object { $_.ToString("x2") })
    if ($KeyLine) {
        $EnvLines = $EnvLines | ForEach-Object { if ($_ -match '^BACKEND_ACCESS_KEY=') { "BACKEND_ACCESS_KEY=$NewKey" } else { $_ } }
        Set-Content -Path ".env" -Value $EnvLines
    } else {
        # Leading newline: .env may not end with one, and the key must start its own line.
        Add-Content -Path ".env" -Value "`nBACKEND_ACCESS_KEY=$NewKey"
    }
    Write-Host "==> Generated BACKEND_ACCESS_KEY in .env" -ForegroundColor Cyan
}

# 2. Check Docker Desktop
try {
    docker info | Out-Null
} catch {
    Write-Error "Docker Desktop is not running. Please start Docker Desktop and try again."
    exit 1
}

# 3. Create ai_mesh_network
try {
    docker network inspect ai_mesh_network | Out-Null
} catch {
    Write-Host "==> Creating ai_mesh_network" -ForegroundColor Cyan
    docker network create ai_mesh_network | Out-Null
}

# 4. Check Ollama
$OllamaUrl = "http://127.0.0.1:11434"
try {
    $resp = Invoke-RestMethod -Uri "$OllamaUrl/api/tags" -Method Get -TimeoutSec 3
    Write-Host "[OK] Ollama is connected" -ForegroundColor Green
} catch {
    Write-Warning "Ollama is not reachable at $OllamaUrl. Please start Ollama or run 'ollama serve'."
}

# 5. Bring up infra
$infraServices = @("postgres", "neo4j", "redis", "nats")
if ($Mode -eq "full") {
    $infraServices += "livekit"
}

Write-Host "==> Bringing up infrastructure containers..." -ForegroundColor Cyan
docker compose -f docker-compose.infra.yml -f docker-compose.prod.yml up -d $infraServices

# 6. Wait for Postgres
Write-Host "==> Waiting for Postgres to become healthy..." -ForegroundColor Cyan
$postgresReady = $false
for ($i = 0; $i -lt 30; $i++) {
    $status = (docker inspect --format='{{.State.Health.Status}}' postgres_db 2>$null)
    if ($status -eq "healthy") {
        $postgresReady = $true
        break
    }
    Start-Sleep -Seconds 2
}

if (-not $postgresReady) {
    Write-Warning "Postgres is still initializing; proceeding with launch."
}

# 7. Start Mesh Layer
$composeFiles = @("-f", "docker-compose.infra.yml", "-f", "docker-compose.prod.yml")
if ($Mode -eq "light") { $composeFiles += @("-f", "docker-compose.light.yml") }
if ($Mode -eq "heavy") { $composeFiles += @("-f", "docker-compose.heavy.yml") }

$upArgs = @("up", "-d", "--build")
if ($Vision) {
    $upArgs = @("--profile", "vision") + $upArgs
}

Write-Host "==> Starting AI Friend 9-agent cognitive mesh..." -ForegroundColor Cyan
docker compose @composeFiles @upArgs

Write-Host "`n[OK] AI Friend mesh is up! Check status with: docker compose ps" -ForegroundColor Green
Write-Host "Web UI available at: http://localhost:3000" -ForegroundColor Cyan
