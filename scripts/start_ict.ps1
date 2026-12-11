<#
Start the ICT analyst in its own window. Safe to run twice: it won't start a second copy.
If the program crashes, the window restarts it after 30 seconds. Stop it with stop_ict.ps1.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$running = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'signalbot\.ict' })
if ($running.Count -gt 0) { Write-Host 'The ICT analyst is already running.'; exit 0 }
New-Item -ItemType Directory -Force (Join-Path $root 'logs'), (Join-Path $root 'data\ict') | Out-Null
Remove-Item (Join-Path $root 'data\ict\STOP') -ErrorAction SilentlyContinue
$loop = @"
`$Host.UI.RawUI.WindowTitle = 'ICT analyst'
Set-Location '$root'
while (`$true) {
    uv run python -m signalbot.ict *>&1 | Tee-Object -FilePath 'logs\ict-window.log' -Append
    if (Test-Path 'data\ict\STOP') { Write-Host 'Stopped on request.'; break }
    Write-Host 'The analyst exited unexpectedly. Restarting in 30 seconds...'
    Start-Sleep -Seconds 30
}
"@
Start-Process pwsh -ArgumentList '-NoProfile', '-NoExit', '-Command', $loop
Write-Host 'Started the ICT analyst in its own window.'
