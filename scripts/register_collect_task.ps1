# Registers the NotADegenCollect scheduled task (paper-only forecast collection).
# Run once from the NotADegen folder in a normal (non-admin) PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1
# Optional: -BackupDir "C:\Users\<you>\OneDrive\NotADegenBackups" for an off-machine ledger copy.
# Remove with: Unregister-ScheduledTask -TaskName NotADegenCollect -Confirm:$false
#
# Reliability choices:
# - Hourly from 08:05 to 23:05 local time, plus once at log-on.
# - StartWhenAvailable: a run missed while the PC was asleep or off starts as soon as it is back.
#   Missed horizons are not back-filled; forecasts always carry their true lead time.
# - MultipleInstances IgnoreNew + the program's own run lock: runs never overlap.
# - 30-minute execution limit; runs on battery; needs a network (otherwise it is skipped and
#   the next run catches up).
# - Full path to uv.exe is stored, because scheduled tasks do not see your interactive PATH.
# - Runs as you, only while you are logged on: no password is stored.
# - The football-data.org key stays in your local .env; it is not put in the task.
param([string]$BackupDir = "")
$repo = (Get-Location).Path
if (-not (Test-Path -LiteralPath (Join-Path $repo "pyproject.toml"))) {
  throw "Run this from the NotADegen folder (pyproject.toml not found in $repo)."
}
$uv = (Get-Command uv -ErrorAction Stop).Source
if ($BackupDir -ne "") {
  [Environment]::SetEnvironmentVariable("NOTADEGEN_BACKUP_DIR", $BackupDir, "User")
  Write-Host "Ledger backups will also be copied to $BackupDir"
}
$wrapper = Join-Path $repo "scripts\collect_once.ps1"
$arg = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$wrapper`" -Repo `"$repo`" -Uv `"$uv`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg -WorkingDirectory $repo
$triggers = @(8..23 | ForEach-Object { New-ScheduledTaskTrigger -Daily -At ("{0:D2}:05" -f $_) })
$triggers += New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
  -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries -RunOnlyIfNetworkAvailable
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "NotADegenCollect" -Action $action -Trigger $triggers `
  -Settings $settings -Principal $principal -Force `
  -Description "NotADegen paper-only prospective forecast collection" | Out-Null
Write-Host "Registered NotADegenCollect: hourly 08:05-23:05 and at log-on; uv = $uv"
Write-Host "Test it now:  Start-ScheduledTask -TaskName NotADegenCollect"
Write-Host "Then check:   Get-Content data\logs\collect.log -Tail 20 ; Get-Content data\reports\last_run.json"
