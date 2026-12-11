<#
Create (or update) a Task Scheduler task that starts the ICT analyst when the user signs in.
#>
$ErrorActionPreference = 'Stop'
$name = 'Start ICT Analyst at sign-in'
$launcher = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Start ICT Analyst.cmd'
if (-not (Test-Path $launcher)) { throw "The launcher wasn't found: $launcher" }
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\cmd.exe" -Argument "/c `"`"$launcher`"`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$trigger.Delay = 'PT2M'
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Starts the ICT analyst (signal-only, public data, no trading).' -Force | Out-Null
Write-Host "Task '$name' is set to run $launcher at sign-in."
