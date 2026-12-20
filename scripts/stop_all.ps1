<#
Stop everything safely: the bot and the collector, then the database.

    pwsh -File scripts/stop_all.ps1

The bot finishes any message it's sending, and the collector finishes any update
it's saving. Then the database shuts down cleanly. Nothing is forced unless you
agree after 3 minutes.
#>
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

function Write-Step([string]$text) { Write-Host "`n== $text" -ForegroundColor Cyan }

function Get-Program([string]$name) {
    $pattern = "signalbot(\.cli|\.exe)?`"?\s+$name(\s|`"|$)"
    # Only the program itself, not the window or uv that started it, which can outlive it.
    @(Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'python.exe', 'signalbot.exe' -and $_.CommandLine -match $pattern })
}

Write-Step 'Bot and collector'
$logs = Join-Path $root 'logs'
New-Item -ItemType Directory -Force $logs | Out-Null
foreach ($program in 'bot', 'collector') {
    New-Item -ItemType File -Force (Join-Path $logs "stop-$program.request") | Out-Null
}
Write-Host 'Asked both to stop. Waiting for them to finish what they are doing...'
$deadline = (Get-Date).AddMinutes(3)
while ((Get-Program 'bot').Count + (Get-Program 'run').Count -gt 0) {
    if ((Get-Date) -gt $deadline) {
        $left = @('bot', 'run') | Where-Object { (Get-Program $_).Count -gt 0 }
        Write-Host "Still running after 3 minutes: $($left -join ', ')" -ForegroundColor Yellow
        $answer = Read-Host 'Force them to stop? A message being sent may not arrive. (y/N)'
        if ($answer -ne 'y') {
            Write-Host 'Nothing was forced. The database is still running.'
            exit 1
        }
        foreach ($name in $left) { Get-Program $name | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } }
        Start-Sleep -Seconds 2
        break
    }
    Start-Sleep -Seconds 2
}
foreach ($program in 'bot', 'collector') {
    Remove-Item (Join-Path $logs "stop-$program.request") -ErrorAction SilentlyContinue
}
Write-Host 'The bot and the collector have stopped.'

Write-Step 'Database'
$since = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
& docker info --format '{{.ServerVersion}}' *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Docker is not running, so the database is already stopped.'
    exit 0
}
& docker compose stop
if ($LASTEXITCODE -ne 0) { throw 'The database did not stop. Check Docker Desktop.' }
$log = & docker compose logs --since $since db 2>&1
if ($log | Select-String 'database system is shut down') {
    Write-Host 'The database shut down cleanly.' -ForegroundColor Green
} else {
    Write-Host 'The database stopped, but its log did not confirm a clean shutdown:' -ForegroundColor Yellow
    $log | Select-Object -Last 10
    exit 1
}
Write-Host "`nEverything is stopped. Docker Desktop itself is still open." -ForegroundColor Green
