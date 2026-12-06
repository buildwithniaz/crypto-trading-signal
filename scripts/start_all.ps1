<#
Start everything: Docker, the database, then the collector and the bot, each in its
own window.

    pwsh -File scripts/start_all.ps1

It's safe to run twice: a program that's already running isn't started again.
Scanning and Claude's review only happen if they're turned on in config/settings.toml.
#>
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$started = Get-Date
# Keep each start's output, so a start nobody watched (at sign-in) can be checked later.
New-Item -ItemType Directory -Force (Join-Path $root 'logs') | Out-Null
Start-Transcript -Path (Join-Path $root 'logs\start_all.log') -Append | Out-Null

function Write-Step([string]$text) { Write-Host "`n== $text" -ForegroundColor Cyan }

function Test-Docker {
    & docker info --format '{{.ServerVersion}}' *> $null
    return $LASTEXITCODE -eq 0
}

function Get-Program([string]$name) {
    # Matches "signalbot run" or "signalbot bot", however they were started.
    $pattern = "signalbot(\.cli|\.exe)?`"?\s+$name(\s|`"|$)"
    # Only the program itself, not the window or uv that started it, which can outlive it.
    @(Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'python.exe', 'signalbot.exe' -and $_.CommandLine -match $pattern })
}

Write-Step 'Docker'
if (Test-Docker) {
    Write-Host 'Docker is running.'
} else {
    $app = @(
        "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe",
        "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $app) { throw 'Docker Desktop is not running, and it was not found. Start it, then try again.' }
    Write-Host 'Starting Docker Desktop...'
    Start-Process $app
    $deadline = (Get-Date).AddMinutes(5)
    while (-not (Test-Docker)) {
        if ((Get-Date) -gt $deadline) { throw 'Docker did not start within 5 minutes.' }
        Start-Sleep -Seconds 5
    }
    Write-Host 'Docker is running.'
}

Write-Step 'Database'
& docker compose up -d --wait
if ($LASTEXITCODE -ne 0) { throw 'The database did not start. Check Docker Desktop.' }
Write-Host 'The database is running and healthy.'

Write-Step 'Collector and bot'
foreach ($program in 'collector', 'bot') {
    # An old stop request must not stop them at once.
    Remove-Item (Join-Path $root "logs\stop-$program.request") -ErrorAction SilentlyContinue
}
$windows = [ordered]@{ collector = @('run', 'Crypto collector'); bot = @('bot', 'Crypto bot') }
$botWasRunning = $false
foreach ($program in $windows.Keys) {
    $command, $title = $windows[$program]
    if ((Get-Program $command).Count -gt 0) {
        Write-Host "The $program is already running."
        if ($program -eq 'bot') { $botWasRunning = $true }
        continue
    }
    # The output is also saved, so a failure can be read after the window closes.
    $script = "`$Host.UI.RawUI.WindowTitle = '$title'; Set-Location '$root'; uv run signalbot $command *>&1 | Tee-Object -FilePath 'logs\$program-window.log'"
    Start-Process pwsh -ArgumentList '-NoProfile', '-NoExit', '-Command', $script
    Write-Host "Started the $program in its own window ($title)."
}

Write-Step 'Checking'
$log = Join-Path $root 'logs\bot.log'
$deadline = (Get-Date).AddSeconds(90)
# A bot that was already running has nothing new to wait for.
$ready = $botWasRunning
while (-not $ready -and (Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 3
    if (Test-Path $log) {
        $lines = Get-Content $log -Tail 50 | Where-Object { $_ -match '^(\S+)Z ' -and [datetime]$Matches[1] -ge $started.ToUniversalTime().AddSeconds(-5) }
        $ready = [bool]($lines | Select-String 'the bot is running')
        if ($lines | Select-String 'the bot stopped|Missing or wrong') { break }
    }
}
$collector = (Get-Program 'run').Count -gt 0
$bot = (Get-Program 'bot').Count -gt 0
Write-Host ("Collector: " + $(if ($collector) { 'running' } else { 'NOT RUNNING' }))
Write-Host ("Bot: " + $(if ($ready -and $bot) { 'running' } elseif ($bot) { 'started, still connecting' } else { 'NOT RUNNING' }))
if (-not ($collector -and $bot)) {
    Write-Host 'Something did not start. Look at its window for the reason.' -ForegroundColor Yellow
    exit 1
}
Write-Host "`nAll started. Use the Stop script to stop everything safely." -ForegroundColor Green
