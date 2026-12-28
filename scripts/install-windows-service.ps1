# Register IELTS Speaking AI Agent as a 24/7 Windows Background Task
# Run in PowerShell: powershell -ExecutionPolicy Bypass -File scripts\install-windows-service.ps1

$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $PSScriptRoot
$PythonExe = Join-Path $ProjectDir ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = Join-Path $ProjectDir ".venv\Scripts\python.exe"
}
if (-not (Test-Path $PythonExe)) {
    Write-Error "Virtual environment not found. Please run start.bat once first to create .venv."
    exit 1
}

$WatchdogScript = Join-Path $ProjectDir "scripts\watchdog.py"
$TaskName = "EasyAutoDialogueIELTS24x7"

$Action = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$WatchdogScript`"" -WorkingDirectory $ProjectDir
$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Days 0)

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
Start-ScheduledTask -TaskName $TaskName

Write-Host "Installed and started 24/7 background task: $TaskName" -ForegroundColor Green
Write-Host "Open http://127.0.0.1:8765 in your browser." -ForegroundColor Cyan
