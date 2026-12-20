<#
Ask the ICT analyst to stop. It finishes its current step and exits within about a minute.
#>
$root = Split-Path $PSScriptRoot -Parent
New-Item -ItemType Directory -Force (Join-Path $root 'data\ict') | Out-Null
Set-Content (Join-Path $root 'data\ict\STOP') (Get-Date -Format o)
Write-Host 'Stop requested. The ICT analyst will exit within about a minute.'
