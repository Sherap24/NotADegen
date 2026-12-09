# Registers a Windows Task Scheduler job that refreshes football-data.org data and records
# prospective forecasts three times a day. Run once from the NotADegen folder:
#   powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1
# Remove with: Unregister-ScheduledTask -TaskName NotADegenCollect -Confirm:$false
# The API key is read from your local .env file by the program; it is not stored in the task.
$repo = (Get-Location).Path
$cmd = "cd `"$repo`"; uv run notadegen fetch-current; uv run notadegen collect *>> data\collect.log"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -Command $cmd"
$triggers = @("09:00", "15:00", "21:00") | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ }
Register-ScheduledTask -TaskName "NotADegenCollect" -Action $action -Trigger $triggers `
  -Description "NotADegen paper-only prospective forecast collection" -Force
Write-Host "Registered NotADegenCollect (09:00, 15:00, 21:00 local time). Log: data\collect.log"
