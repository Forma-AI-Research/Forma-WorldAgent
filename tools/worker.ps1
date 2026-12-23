param(
    [string]$IsaacLauncher = $env:FORMA_ISAAC_PYTHON,
    [int]$Relay = 0,
    [int]$IdleSeconds = 43200
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$path = Join-Path $root 'workers\bridge.py'
if (-not (Test-Path -LiteralPath $IsaacLauncher)) {throw 'Missing Isaac Sim python.bat'}
if (-not (Test-Path -LiteralPath $path)) {throw 'Use the matching checkout, including workers'}
if ($Relay -lt 0 -or $Relay -gt 65535) {throw 'Relay port must be 0 for direct routing, or a local TCP port number'}
$env:PYTHONUTF8='1'
if (-not $env:CONDA_PREFIX) {throw 'Activate the forma-bridge Conda environment first'}
$python = Join-Path $env:CONDA_PREFIX 'python.exe'
& $python -u $path --sim $IsaacLauncher --relay $Relay --idle $IdleSeconds
exit $LASTEXITCODE
