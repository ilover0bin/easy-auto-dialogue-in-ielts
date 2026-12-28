# Uninstall the 24/7 Windows Background Task
$TaskName = "EasyAutoDialogueIELTS24x7"
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed scheduled task: $TaskName" -ForegroundColor Yellow
} else {
    Write-Host "Scheduled task $TaskName was not found."
}
