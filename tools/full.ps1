[CmdletBinding()]
param(
  [string]$Work = 'D:\CodexBench\2026-12-26\new-chat\work\libero_eval',
  [string]$Python = 'D:\anaconda\envs\feng\python.exe',
  [string]$Rua = "$Work\primary",
  [string]$Run = 'runs\libero-full01',
  [decimal]$Reserve = 5,
  [switch]$Preflight
)
$ErrorActionPreference='Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
if (Test-Path -LiteralPath (Join-Path $Run 'PAUSE')) {
    throw "Operator pause is active. No paid requests issued."
}
$env:RUA_HOME=(Resolve-Path -LiteralPath $Rua).Path
. "$PSScriptRoot\setup.ps1" -Work $Work -Python $Python
$opt=@()
if ($Preflight) { $opt+='--preflight' }
& $Python -B -u -m bench.full $Run --reserve $Reserve @opt
if ($LASTEXITCODE -ne 0) {throw "Run paused. Inspect $Run\status.json before resuming."}
