# One unattended collection run, called by the NotADegenCollect scheduled task.
# All the logic (locking, retries, logging, ledger backup) is in `notadegen scheduled-run`;
# this wrapper only fixes the working directory and the uv path, which a scheduled task
# does not inherit from your interactive PATH.
param(
  [Parameter(Mandatory = $true)][string]$Repo,
  [Parameter(Mandatory = $true)][string]$Uv
)
$ErrorActionPreference = "Continue"
Set-Location -LiteralPath $Repo
New-Item -ItemType Directory -Force -Path "data\logs" | Out-Null
$stamp = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
if (-not (Test-Path -LiteralPath $Uv)) {
  Add-Content -Path "data\logs\task_wrapper.log" -Value "$stamp ERROR uv not found at $Uv; re-run scripts\register_collect_task.ps1"
  exit 2
}
& $Uv run --locked notadegen scheduled-run *>> "data\logs\task_stdout.log"
$code = $LASTEXITCODE
Add-Content -Path "data\logs\task_wrapper.log" -Value "$stamp exit $code"
exit $code
