# Registers (or re-registers) the NotADegenCollect scheduled task (paper-only forecast collection).
# Run from the NotADegen folder in a normal (non-admin) PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1
# Optional: -BackupDir "C:\Users\<you>\OneDrive\NotADegenBackups" for an off-machine ledger copy.
# Optional: -ValidateOnly builds and checks the task definition without registering it.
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
# - Runs as you, only while you are logged on: no password is stored, no admin rights needed.
# - The user is the signed-in Windows identity (its SID for the task, DOMAIN\name for the
#   log-on trigger). A bare $env:USERNAME is not used: for Microsoft or work accounts it may not
#   resolve, which made Register-ScheduledTask fail with "The parameter is incorrect".
# - Any failure stops the script with an error; success is printed only after the registered
#   task has been read back and checked (enabled, user, program and arguments).
# - The football-data.org key stays in your local .env; it is not put in the task.
param(
  [string]$BackupDir = "",
  [string]$TaskName = "NotADegenCollect",
  [switch]$ValidateOnly
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$repo = (Get-Location).Path
if (-not (Test-Path -LiteralPath (Join-Path $repo "pyproject.toml"))) {
  throw "Run this from the NotADegen folder (pyproject.toml not found in $repo)."
}
$uv = (Get-Command uv -ErrorAction Stop).Source
if (-not (Test-Path -LiteralPath $uv)) { throw "uv was found on PATH but $uv does not exist." }
$wrapper = Join-Path $repo "scripts\collect_once.ps1"
if (-not (Test-Path -LiteralPath $wrapper)) { throw "Missing $wrapper." }

$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$userName = $identity.Name          # fully qualified, e.g. DESKTOP-ABC\asahi or AzureAD\asahi
$userSid = $identity.User.Value     # e.g. S-1-5-21-...
if (-not $userName -or -not $userSid) { throw "Could not resolve the current Windows identity." }

$arg = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$wrapper`" -Repo `"$repo`" -Uv `"$uv`""
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $arg -WorkingDirectory $repo
$triggers = @(8..23 | ForEach-Object { New-ScheduledTaskTrigger -Daily -At ("{0:D2}:05" -f $_) })
$triggers += New-ScheduledTaskTrigger -AtLogOn -User $userName
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
  -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries -RunOnlyIfNetworkAvailable
$principal = New-ScheduledTaskPrincipal -UserId $userSid -LogonType Interactive -RunLevel Limited
$task = New-ScheduledTask -Action $action -Trigger $triggers -Settings $settings `
  -Principal $principal -Description "NotADegen paper-only prospective forecast collection"

if ($ValidateOnly) {
  Write-Host "Task definition is valid for $userName ($userSid); uv = $uv. Nothing was registered."
  exit 0
}

if ($BackupDir -ne "") {
  [Environment]::SetEnvironmentVariable("NOTADEGEN_BACKUP_DIR", $BackupDir, "User")
  Write-Host "Ledger backups will also be copied to $BackupDir"
}

# -Force replaces an existing task (enabled or disabled) in one step; it is then enabled
# explicitly, so a task disabled earlier (for example during an update) does not stay off.
Register-ScheduledTask -TaskName $TaskName -InputObject $task -Force | Out-Null
Enable-ScheduledTask -TaskName $TaskName | Out-Null

# Read the task back and check it before reporting success.
$got = Get-ScheduledTask -TaskName $TaskName
$problems = @()
if ($got.State -eq "Disabled") { $problems += "task is disabled" }
$gotUser = [string]$got.Principal.UserId
# Task Scheduler may report the user as a SID, DOMAIN\name or name: accept any form of this user.
$short = $userName.Split("\")[-1]
$sameUser = @($userSid, $userName, $short) -contains $gotUser
if (-not $sameUser) {
  try {
    $sameUser = (New-Object System.Security.Principal.NTAccount($gotUser)).Translate(
      [System.Security.Principal.SecurityIdentifier]).Value -eq $userSid
  } catch { $sameUser = $false }
}
if (-not $sameUser) { $problems += "task user is '$gotUser', expected $userName ($userSid)" }
$act = @($got.Actions)[0]
if ($act.Execute -ne "powershell.exe") { $problems += "program is '$($act.Execute)'" }
if ($act.Arguments -notlike "*$uv*") { $problems += "arguments do not contain the uv path $uv" }
if ($act.Arguments -notlike "*$wrapper*") { $problems += "arguments do not contain $wrapper" }
if (@($got.Triggers).Count -ne 17) { $problems += "expected 17 triggers, found $(@($got.Triggers).Count)" }
if ($problems.Count -gt 0) {
  throw "Task $TaskName was registered but does not look right: $($problems -join '; ')"
}

Write-Host "Registered and verified ${TaskName}: enabled, runs as $userName, hourly 08:05-23:05 and at log-on; uv = $uv"
Write-Host "Test it now:  Start-ScheduledTask -TaskName $TaskName"
Write-Host "Then check:   Get-Content data\logs\collect.log -Tail 20 ; Get-Content data\reports\last_run.json"
