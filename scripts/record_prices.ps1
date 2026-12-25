# One hour of the private price recorder, called by the NotADegenPrices scheduled task.
# It sleeps between checks and saves prices only when a match enters a recording window.
param(
  [Parameter(Mandatory = $true)][string]$Repo,
  [Parameter(Mandatory = $true)][string]$Uv
)
$ErrorActionPreference = "Continue"
Set-Location -LiteralPath $Repo
New-Item -ItemType Directory -Force -Path "data\logs" | Out-Null
$log = "data\logs\prices.log"
if ((Test-Path -LiteralPath $log) -and ((Get-Item -LiteralPath $log).Length -gt 5MB)) {
  Move-Item -LiteralPath $log -Destination "$log.1" -Force
}
& $Uv run --locked notadegen prices-record --minutes 58 *>> $log
exit $LASTEXITCODE
