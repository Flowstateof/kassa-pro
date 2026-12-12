# Magazanin komputerinde BIR DEFE isledilir: Windows acilanda Kassa Pro gozetcisi ozu baslayir.
# Istifade:  powershell -ExecutionPolicy Bypass -File install_autostart.ps1
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$wd = Join-Path $here "watchdog.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$wd`"" -WorkingDirectory $here
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "Kassa Pro" -Action $action -Trigger $trigger -Settings $settings -Description "Kassa Pro serveri ve gozetcisi" -Force | Out-Null
Write-Host "Hazirdir: Windows acilanda Kassa Pro ozu baslayacaq. Indi baslatmaq ucun: Start-ScheduledTask -TaskName 'Kassa Pro'"
