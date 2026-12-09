# Registers a Windows Task Scheduler job that refreshes football-data.org data and records
# prospective forecasts every hour from 08:00 to 23:00 local time (so every usual kickoff time
# gets a T-72h, T-24h and T-3h forecast). Run once from the NotADegen folder:
#   powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1
# Remove with: Unregister-ScheduledTask -TaskName NotADegenCollect -Confirm:$false
# The API key is read from your local .env file by the program; it is not stored in the task.
# Each run makes at most 2 API requests (well inside the free tier's 10 per minute).
$repo = (Get-Location).Path
$cmd = "Set-Location `"$repo`"; uv run notadegen fetch-current *>> data\collect.log; " +
       "uv run notadegen collect *>> data\collect.log"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -Command $cmd"
$triggers = 8..23 | ForEach-Object { New-ScheduledTaskTrigger -Daily -At ("{0:D2}:05" -f $_) }
Register-ScheduledTask -TaskName "NotADegenCollect" -Action $action -Trigger $triggers `
  -Description "NotADegen paper-only prospective forecast collection" -Force
Write-Host "Registered NotADegenCollect (hourly, 08:05-23:05 local time). Log: data\collect.log"
