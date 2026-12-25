# Registers (or re-registers) the NotADegenCollect scheduled task (paper-only forecast collection).
# Run from the NotADegen folder in a normal (non-admin) PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\register_collect_task.ps1
# Options:
#   -BackupDir "C:\Users\<you>\OneDrive\NotADegenBackups"   off-machine ledger copies
#   -ValidateOnly        ask Task Scheduler to check the definition; nothing is registered
#   -NoLogonTrigger      hourly triggers only (no extra run at log-on)
#   -Prices              register the private price recorder instead (docs/prices.md): task
#                        NotADegenPrices, hourly, each run lasting about an hour
#   -WriteDiagnostics    save the task definition, with your account replaced by placeholders,
#                        to data\logs\task_definition_redacted.xml
# Remove with: Unregister-ScheduledTask -TaskName NotADegenCollect -Confirm:$false
#
# How the task is registered (Microsoft, "Security Contexts for Running Tasks"): the definition is
# written as Task Scheduler XML with an InteractiveToken principal that names no user, and it is
# registered through the Task Scheduler COM API with logon type TASK_LOGON_INTERACTIVE_TOKEN and
# no user or password. Task Scheduler then registers it "with the credentials of the user that
# called the Connect method", i.e. you. This avoids writing your account name or SID into the
# principal, which is where Register-ScheduledTask failed on the owner's PC ("The parameter is
# incorrect", UserId). Non-administrators may register tasks for themselves this way without a
# password; the task runs only while you are logged on, with least privilege, never as SYSTEM.
#
# The log-on trigger is the only element that names you (it fires when that user logs on). If
# Task Scheduler rejects exactly that element, the task is registered hourly-only and the script
# says so; any other failure stops the script and names the element Task Scheduler rejected.
#
# Reliability choices (unchanged):
# - Hourly at :05 around the clock (00:05-23:05 local time), plus once at log-on when accepted.
#   The 2026-12 forecast review found no T-3h forecasts at all: early UK kickoffs (12:30 UK) have
#   their T-3h window before 08:05 in US time zones. Use -DaytimeOnly for the old 08:05-23:05.
# - -WakeToRun (opt-in) lets the task wake a sleeping PC for each run; it needs wake timers
#   allowed in Windows power options. Without it, a sleeping PC misses those windows.
# - StartWhenAvailable: a run missed while the PC was asleep or off starts as soon as it is back.
#   Missed horizons are not back-filled; forecasts always carry their true lead time.
# - MultipleInstances IgnoreNew + the program's own run lock: runs never overlap.
# - 30-minute execution limit; runs on battery; needs a network.
# - Full path to uv.exe is stored, because scheduled tasks do not see your interactive PATH.
# - The football-data.org key stays in your local .env; it is not put in the task.
# - Success is printed only after the registered task has been read back and checked.
param(
  [string]$BackupDir = "",
  [string]$TaskName = "NotADegenCollect",
  [string]$Uv = "",
  [switch]$ValidateOnly,
  [switch]$NoLogonTrigger,
  [switch]$WriteDiagnostics,
  [switch]$DaytimeOnly,
  [switch]$WakeToRun,
  [switch]$Prices
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$repo = (Get-Location).Path
if (-not (Test-Path -LiteralPath (Join-Path $repo "pyproject.toml"))) {
  throw "Run this from the NotADegen folder (pyproject.toml not found in $repo)."
}
if ($Uv -eq "") { $Uv = (Get-Command uv -ErrorAction Stop).Source }
if (-not (Test-Path -LiteralPath $Uv)) { throw "uv not found at $Uv." }
$job = "collect_once.ps1"
$limit = "PT30M"
$about = "NotADegen paper-only prospective forecast collection"
if ($Prices) {
  if ($BackupDir -ne "") { throw "-BackupDir is for forecasts and cannot be used with -Prices." }
  if (-not $PSBoundParameters.ContainsKey("TaskName")) { $TaskName = "NotADegenPrices" }
  $job = "record_prices.ps1"
  $limit = "PT1H10M"
  $about = "NotADegen private price recorder (paper only)"
}
$wrapper = Join-Path $repo "scripts\$job"
if (-not (Test-Path -LiteralPath $wrapper)) { throw "Missing $wrapper." }

$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$userName = $identity.Name
$userSid = $identity.User.Value
$domainPart = $userName.Split("\")[0]
if ($domainPart -eq $env:COMPUTERNAME) { $accountKind = "local account" }
elseif ($domainPart -eq "AzureAD") { $accountKind = "Microsoft Entra (AzureAD) account" }
else { $accountKind = "domain or other account" }

$hours = if ($DaytimeOnly) { @(8..23) } else { @(0..23) }

function Esc([string]$s) { return [System.Security.SecurityElement]::Escape($s) }

function New-TaskXml([bool]$withLogon) {
  $start = (Get-Date).ToString("yyyy-MM-dd")
  $lines = @(
    '<?xml version="1.0" encoding="UTF-16"?>',
    '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">',
    ('  <RegistrationInfo><Description>{0}</Description></RegistrationInfo>' -f $about),
    '  <Triggers>'
  )
  foreach ($h in $hours) {
    $lines += ('    <CalendarTrigger><StartBoundary>{0}T{1:D2}:05:00</StartBoundary><Enabled>true</Enabled><ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger>' -f $start, $h)
  }
  if ($withLogon) {
    $lines += ('    <LogonTrigger><Enabled>true</Enabled><UserId>{0}</UserId></LogonTrigger>' -f (Esc $userName))
  }
  $arg = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$wrapper`" -Repo `"$repo`" -Uv `"$Uv`""
  $lines += @(
    '  </Triggers>',
    '  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>',
    '  <Settings>',
    '    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>',
    '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>',
    '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>',
    '    <StartWhenAvailable>true</StartWhenAvailable>',
    ('    <WakeToRun>{0}</WakeToRun>' -f $(if ($WakeToRun) { 'true' } else { 'false' })),
    '    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>',
    '    <AllowStartOnDemand>true</AllowStartOnDemand>',
    '    <Enabled>true</Enabled>',
    ('    <ExecutionTimeLimit>{0}</ExecutionTimeLimit>' -f $limit),
    '  </Settings>',
    '  <Actions Context="Author"><Exec>',
    ('    <Command>powershell.exe</Command><Arguments>{0}</Arguments><WorkingDirectory>{1}</WorkingDirectory>' -f (Esc $arg), (Esc $repo)),
    '  </Exec></Actions>',
    '</Task>'
  )
  return ($lines -join "`r`n")
}

function Hide-Account([string]$text) {
  $t = $text.Replace($userSid, "<SID>").Replace($userName, "<ACCOUNT>")
  if ($env:USERNAME) { $t = $t.Replace($env:USERNAME, "<USER>") }
  return $t
}

# TASK_VALIDATE_ONLY = 1, TASK_CREATE_OR_UPDATE = 6, TASK_LOGON_INTERACTIVE_TOKEN = 3.
# Returns $null on success, else a hashtable with Line, Element and Message (account hidden).
function Try-Register([string]$xml, [int]$flags) {
  try {
    $svc = New-Object -ComObject "Schedule.Service"
    $svc.Connect()
    $root = $svc.GetFolder("\")
    $root.RegisterTask($TaskName, $xml, $flags, $null, $null, 3, $null) | Out-Null
    return $null
  } catch {
    $msg = Hide-Account ([string]$_.Exception.Message)
    $line = $null
    $element = $null
    if ($msg -match '\((\d+),(\d+)\):(\w+)') { $line = [int]$Matches[1]; $element = $Matches[3] }
    return @{ Line = $line; Element = $element; Message = $msg.Trim() }
  }
}

$withLogon = -not $NoLogonTrigger
$xml = New-TaskXml $withLogon
$logonLine = 4 + $hours.Count + 1   # header lines + hourly triggers + 1: the LogonTrigger line

if ($WriteDiagnostics) {
  New-Item -ItemType Directory -Force -Path (Join-Path $repo "data\logs") | Out-Null
  $diag = Join-Path $repo "data\logs\task_definition_redacted.xml"
  Set-Content -LiteralPath $diag -Value (Hide-Account $xml) -Encoding UTF8
  Write-Host "Account type: $accountKind. Redacted task definition written to $diag"
}

if ($ValidateOnly) { $flags = 1 } else { $flags = 6 }
$failure = Try-Register $xml $flags
if ($failure -and $withLogon -and $failure.Line -eq $logonLine) {
  Write-Warning ("Task Scheduler rejected the log-on trigger on this PC (element {0}, line {1}). Registering hourly-only; StartWhenAvailable still catches up after sleep or shutdown." -f $failure.Element, $failure.Line)
  $withLogon = $false
  $xml = New-TaskXml $false
  $failure = Try-Register $xml $flags
}
if ($failure) {
  $where = ""
  if ($failure.Line) {
    $text = (Hide-Account $xml).Split("`n")[$failure.Line - 1].Trim()
    $where = " Element '$($failure.Element)' at line $($failure.Line): $text"
  }
  throw "Task Scheduler refused the task definition, so nothing was registered.$where Message: $($failure.Message)"
}
$span = "hourly {0:D2}:05-23:05" -f $hours[0]
if ($WakeToRun) { $span += ", wakes the PC" }
if ($withLogon) { $mode = "$span and at log-on" } else { $mode = "$span (no log-on trigger)" }
if ($ValidateOnly) {
  Write-Host "Task definition accepted by Task Scheduler ($mode; $accountKind). Nothing was registered."
  exit 0
}

if ($BackupDir -ne "") {
  [Environment]::SetEnvironmentVariable("NOTADEGEN_BACKUP_DIR", $BackupDir, "User")
  Write-Host "Ledger backups will also be copied to $BackupDir"
}
Enable-ScheduledTask -TaskName $TaskName | Out-Null

# Read the task back and check it before reporting success.
$got = Get-ScheduledTask -TaskName $TaskName
$problems = @()
if ([string]$got.State -eq "Disabled") { $problems += "task is disabled" }
$gotUser = [string]$got.Principal.UserId
$short = $userName.Split("\")[-1]
$sameUser = @($userSid, $userName, $short) -contains $gotUser
if (-not $sameUser) {
  try {
    $sameUser = (New-Object System.Security.Principal.NTAccount($gotUser)).Translate(
      [System.Security.Principal.SecurityIdentifier]).Value -eq $userSid
  } catch { $sameUser = $false }
}
if (-not $sameUser) { $problems += "task does not run as the current user" }
if ([string]$got.Principal.LogonType -ne "Interactive") { $problems += "logon type is $($got.Principal.LogonType)" }
if ([string]$got.Principal.RunLevel -ne "Limited") { $problems += "run level is $($got.Principal.RunLevel)" }
$act = @($got.Actions)[0]
if ($act.Execute -ne "powershell.exe") { $problems += "program is '$($act.Execute)'" }
if ($act.Arguments -notlike "*$Uv*") { $problems += "arguments do not contain the uv path" }
if ($act.Arguments -notlike "*$wrapper*") { $problems += "arguments do not contain $wrapper" }
if ($withLogon) { $want = $hours.Count + 1 } else { $want = $hours.Count }
if (@($got.Triggers).Count -ne $want) { $problems += "expected $want triggers, found $(@($got.Triggers).Count)" }
if ($problems.Count -gt 0) {
  throw "Task $TaskName was registered but does not look right: $($problems -join '; ')"
}

Write-Host "Registered and verified ${TaskName}: enabled, runs as you ($accountKind, interactive, least privilege), $mode; uv = $Uv"
Write-Host "Test it now:  Start-ScheduledTask -TaskName $TaskName"
if ($Prices) { Write-Host "Then check:   Get-Content data\logs\prices.log -Tail 20" }
else { Write-Host "Then check:   Get-Content data\logs\collect.log -Tail 20 ; Get-Content data\reports\last_run.json" }
