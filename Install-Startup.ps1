# Run once in an elevated Windows PowerShell under the account that owns the configuration.
$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $exe)) { throw 'Create the virtual environment first.' }
$name = 'Downlink Dashboard'
$account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$action = New-ScheduledTaskAction -Execute $exe -WorkingDirectory $PSScriptRoot -Argument '-m uvicorn app:app --host 127.0.0.1 --port 8798 --no-access-log --no-proxy-headers'
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { throw 'Downlink task already exists.' }
if (Get-NetTCPConnection -LocalPort 8798 -State Listen -ErrorAction SilentlyContinue) { throw 'Port 8798 is already occupied.' }
Register-ScheduledTask -TaskName $name -Action $action -Trigger (New-ScheduledTaskTrigger -AtStartup) -Principal $principal -Settings $settings | Out-Null
Start-ScheduledTask -TaskName $name
