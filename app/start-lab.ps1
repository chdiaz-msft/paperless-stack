<#
.SYNOPSIS
    Start the already-provisioned document lab with one command.

.DESCRIPTION
    Starts Docker Desktop if needed, the lab database (applying any pending
    schema migrations), the optional Paperless
    repository, then the web server, worker and repository sync as background
    processes logging to .local\logs. Opens the browser once the site answers.
    Press Ctrl+C to stop everything this script started.

    -Demo seeds a separate walkthrough on first use. Normal startup never
    seeds data or resets accounts. See Documentation.md for installation.

.EXAMPLE
    .\start-lab.ps1                 # full lab with repository (laboperator)
    .\start-lab.ps1 -NoRepository   # database-only lab (lab-operator)
    .\start-lab.ps1 -Demo           # separate synthetic walkthrough, port 58082
    .\start-lab.ps1 -KeepContainers # leave Docker containers up on exit
    .\start-lab.ps1 -Stop           # clean up after a closed window
#>
[CmdletBinding()]
param(
    [switch]$Demo,
    [switch]$NoRepository,
    [switch]$KeepContainers,
    [switch]$NoBrowser,
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

$py      = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$local   = Join-Path $PSScriptRoot '.local'
$labEnv  = Join-Path $local 'lab.env'
$logDir  = Join-Path $local 'logs'
$pidFile = Join-Path $local 'lab.pids'
$port    = 58080
if ($Demo) {
    $NoRepository = $true
    $KeepContainers = $true
    $pidFile = Join-Path $local 'demo.pids'
    $logDir = Join-Path $logDir 'demo'
    $port = 58082
}
$url     = "http://127.0.0.1:$port/"

function Write-Step($message) { Write-Host "==> $message" -ForegroundColor Cyan }

function Test-Port($number) {
    $client = New-Object System.Net.Sockets.TcpClient
    try { $client.Connect('127.0.0.1', $number); return $true }
    catch { return $false }
    finally { $client.Dispose() }
}

function Invoke-Checked {
    # Run a native command and fail loudly on a non-zero exit code.
    & $args[0] @($args | Select-Object -Skip 1)
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $($args -join ' ')" }
}

function Stop-LabProcesses {
    if (-not (Test-Path $pidFile)) { return }
    foreach ($id in Get-Content $pidFile) {
        if ($id -and (Get-Process -Id $id -ErrorAction SilentlyContinue)) {
            # /T: the venv python.exe is a launcher with a child interpreter.
            taskkill.exe /PID $id /T /F 2>&1 | Out-Null
        }
    }
    Remove-Item $pidFile -ErrorAction SilentlyContinue
}

function Stop-LabContainers {
    Write-Step 'Stopping containers'
    & $py setup_repository.py stop 2>&1 | Out-Null
    docker compose --env-file $labEnv stop db 2>&1 | Out-Null
}

# --- Preflight --------------------------------------------------------------
if (-not (Test-Path $py) -or -not (Test-Path $labEnv)) {
    throw 'The lab is not installed here. Follow "New local-only installation" in Documentation.md first.'
}

if ($Stop) {
    Write-Step 'Stopping lab processes'
    Stop-LabProcesses
    if (-not $Demo) { Stop-LabContainers }
    Write-Host 'Stopped.'
    return
}

if (Test-Port $port) {
    throw "Port $port is already in use. If the lab is running, open $url."
}

# --- Docker -----------------------------------------------------------------
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Step 'Starting Docker Desktop'
    $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
    if (-not (Test-Path $desktop)) { throw 'Docker is not running and Docker Desktop was not found. Start it manually.' }
    Start-Process $desktop
    $deadline = (Get-Date).AddMinutes(3)
    do {
        Start-Sleep -Seconds 3
        docker info *> $null
    } until ($LASTEXITCODE -eq 0 -or (Get-Date) -gt $deadline)
    if ($LASTEXITCODE -ne 0) { throw 'Docker did not become ready within 3 minutes.' }
}

$started = @()
try {
    Write-Step 'Starting lab database'
    if (-not $Demo -or -not (Test-Port 15438)) {
        Invoke-Checked docker compose --env-file $labEnv up --wait db
    }

    if ($Demo) {
        $env:LAB_ENABLE_REPOSITORY = '0'
        Write-Step 'Preparing the isolated synthetic walkthrough'
        Invoke-Checked $py manage.py prepare_demo --settings=poc.demo
    } else {
        Write-Step 'Applying database migrations'
        Invoke-Checked $py manage.py migrate --no-input
    }

    if (-not $NoRepository) {
        Write-Step 'Starting Paperless repository (port 58081)'
        Invoke-Checked $py setup_repository.py setup
    }

    # --- App processes ------------------------------------------------------
    $env:LAB_ENABLE_REPOSITORY = if ($NoRepository) { '0' } else { '1' }
    $env:PYTHONUNBUFFERED = '1'
    New-Item -ItemType Directory -Force $logDir | Out-Null

    $commands = [ordered]@{
        web    = @('manage.py', 'runserver', "127.0.0.1:$port", '--insecure', '--noreload')
        worker = @('manage.py', 'worker')
    }
    if (-not $NoRepository) { $commands.sync = @('manage.py', 'sync_lab', '--watch') }
    if ($Demo) {
        $commands.web += '--settings=poc.demo'
        $commands.worker += '--settings=poc.demo'
    }

    foreach ($name in $commands.Keys) {
        Write-Step "Starting $name (log: $logDir\$name.log)"
        $process = Start-Process -FilePath $py -ArgumentList $commands[$name] `
            -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $logDir "$name.log") `
            -RedirectStandardError  (Join-Path $logDir "$name.err.log")
        $started += [pscustomobject]@{ Name = $name; Process = $process }
        Add-Content $pidFile $process.Id
    }

    Write-Step 'Waiting for the web server'
    $deadline = (Get-Date).AddSeconds(60)
    while (-not (Test-Port $port)) {
        if ($started[0].Process.HasExited) { break }
        if ((Get-Date) -gt $deadline) { throw 'Web server did not start within 60 seconds.' }
        Start-Sleep -Milliseconds 500
    }

    $account = if ($NoRepository) { 'lab-operator' } else { 'laboperator or lab-operator' }
    Write-Host ''
    Write-Host "Lab running at $url  (sign in as $account)" -ForegroundColor Green
    Write-Host "Logs: $logDir"
    Write-Host 'Press Ctrl+C to stop.' -ForegroundColor Yellow
    if (-not $NoBrowser) { Start-Process $url }

    # --- Watch until Ctrl+C or a process dies ------------------------------
    while ($true) {
        if (-not (Test-Path $pidFile)) { break }  # stopped from another terminal with -Stop
        foreach ($item in $started) {
            if ($item.Process.HasExited) {
                Write-Host "`n$($item.Name) exited unexpectedly. Last log lines:" -ForegroundColor Red
                Get-Content (Join-Path $logDir "$($item.Name).err.log") -Tail 20 -ErrorAction SilentlyContinue
                throw "$($item.Name) stopped."
            }
        }
        Start-Sleep -Seconds 2
    }
}
finally {
    Write-Step 'Stopping lab processes'
    Stop-LabProcesses
    if (-not $KeepContainers) { Stop-LabContainers }
    Write-Host 'Lab stopped.'
}
