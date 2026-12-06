<#
Create (or update) the Task Scheduler task that runs the desktop Start launcher when
the user signs in to Windows.

    pwsh -File scripts/register_autostart.ps1

The task runs "Start Crypto Bot.cmd" the same way a double-click does, in the user's
own desktop session, so the programs don't depend on any other program. The Start
script doesn't start a second copy of anything that's already running.
#>
$ErrorActionPreference = 'Stop'
$name = 'Start Crypto Bot at sign-in'
$launcher = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Start Crypto Bot.cmd'
if (-not (Test-Path $launcher)) { throw "The launcher wasn't found: $launcher" }

$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\cmd.exe" -Argument "/c `"`"$launcher`"`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
# A short wait lets Windows and Docker Desktop settle first. The Start script also waits
# up to 5 minutes for Docker.
$trigger.Delay = 'PT1M'
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Starts the crypto signal bot and collector (signal-only, no trading).' -Force | Out-Null
Write-Host "Task '$name' is set to run $launcher at sign-in."
