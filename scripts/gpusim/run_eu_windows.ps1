<#
Installs the environment, checks the PC, runs a sample of the European homes,
shows the measured and estimated time, then asks before the full run.
Start it with run_eu_windows.bat, or in PowerShell:
  powershell -ExecutionPolicy Bypass -File scripts\gpusim\run_eu_windows.ps1
Options: -Bundle <data folder> -OutDir <results folder> -SampleOnly -SampleSize 160
No administrator rights are needed.
#>
param(
    [string]$Bundle,
    [string]$OutDir,
    [switch]$SampleOnly,
    [int]$SampleSize = 160
)

$ErrorActionPreference = 'Continue'

function Stop-Run([string]$Message) {
    Write-Host ''
    Write-Host "STOP: $Message" -ForegroundColor Red
    exit 1
}

function Get-FullPath([string]$Path) {
    $full = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    if ($full.Length -gt 3) { $full = $full.TrimEnd('\') }
    return $full
}

$Repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if ($Bundle) { $Bundle = Get-FullPath $Bundle } else { $Bundle = Join-Path $Repo 'eu_full' }
if ($OutDir) { $OutDir = Get-FullPath $OutDir } else { $OutDir = Join-Path $Repo 'eu_results' }
Set-Location -LiteralPath $Repo

if (-not $env:LOCALAPPDATA) { Stop-Run 'this script is for Windows.' }
$Local = Join-Path $env:LOCALAPPDATA 'openubem'
$Venv = Join-Path $Local 'venv'
$env:UV_PROJECT_ENVIRONMENT = $Venv
$env:UV_PYTHON_PREFERENCE = 'only-managed'
$env:CUPY_CACHE_DIR = Join-Path $Local 'cupy-cache'
$env:PYTHONUTF8 = '1'
$env:PYTHONUNBUFFERED = '1'
$env:PYTHONPATH = $null
$env:PYTHONHOME = $null

foreach ($Needed in 'pyproject.toml', 'uv.lock', 'crates\openubem-py\pyproject.toml', 'openubem', 'scripts') {
    if (-not (Test-Path -LiteralPath (Join-Path $Repo $Needed))) {
        Stop-Run "$Needed is missing in $Repo. Copy it from the original computer."
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $Bundle 'cases.csv'))) {
    Stop-Run "no cases.csv in $Bundle. Copy the eu_full folder there, or use -Bundle."
}
if ($Repo -like '*OneDrive*' -or $OutDir -like '*OneDrive*') {
    Write-Host 'Note: you are inside OneDrive. It works, but pause OneDrive syncing during the run if you can.'
}

Write-Host ''
Write-Host 'Step 1 of 4: installing the program (first time: about 2 GB of downloads).'
if (-not (Test-Path -LiteralPath $Venv)) {
    $Drive = New-Object System.IO.DriveInfo ([System.IO.Path]::GetPathRoot($Local))
    if ($Drive.AvailableFreeSpace -lt 8GB) {
        Write-Host "WARNING: less than 8 GB free on drive $($Drive.Name). The installation may fail." -ForegroundColor Yellow
    }
}
$Uv = $null
$Found = Get-Command uv -ErrorAction SilentlyContinue
if ($Found) { $Uv = $Found.Source }
foreach ($Candidate in (Join-Path $Local 'uv\uv.exe'), (Join-Path $env:USERPROFILE '.local\bin\uv.exe')) {
    if (-not $Uv -and (Test-Path -LiteralPath $Candidate)) { $Uv = $Candidate }
}
if (-not $Uv) {
    Write-Host 'The free installer tool "uv" (from astral.sh) is needed. No administrator rights.'
    $Answer = Read-Host 'Download and install it now? Type yes or no'
    if ($Answer -ne 'yes') { Stop-Run 'uv was not installed. Nothing else was changed.' }
    $env:UV_INSTALL_DIR = Join-Path $Local 'uv'
    $env:UV_NO_MODIFY_PATH = '1'
    $env:INSTALLER_NO_MODIFY_PATH = '1'
    powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; irm https://astral.sh/uv/install.ps1 | iex"
    $Uv = Join-Path $Local 'uv\uv.exe'
    if (-not (Test-Path -LiteralPath $Uv)) { Stop-Run 'uv could not be installed. Check the internet connection.' }
}
$global:LASTEXITCODE = 1
& $Uv sync --frozen --no-install-workspace --no-install-package torch --python 3.11
if ($LASTEXITCODE -ne 0) {
    Stop-Run 'installation failed. Read the lines above: usually no internet, a blocking proxy, or a full disk.'
}
$Python = Join-Path $Venv 'Scripts\python.exe'
$Wheel = Get-ChildItem -LiteralPath (Join-Path $Repo 'wheels') -Filter 'openubem_rust-*.whl' -ErrorAction SilentlyContinue |
    Sort-Object Name | Select-Object -Last 1
if ($Wheel) {
    $global:LASTEXITCODE = 1
    & $Uv pip install --no-deps --python $Python $Wheel.FullName
    if ($LASTEXITCODE -ne 0) { Stop-Run "the faster shading module could not be installed from $($Wheel.FullName). Copy the file again." }
    $global:LASTEXITCODE = 1
    & $Python -c "import _openubem_rust"
    if ($LASTEXITCODE -ne 0) { Stop-Run "the faster shading module was installed but does not load. Read the lines above." }
} else {
    Write-Host 'WARNING: no file wheels\openubem_rust-*.whl. Shading will be much slower. Continuing.' -ForegroundColor Yellow
}
$Runner = Join-Path $Repo 'scripts\gpusim\eu_gpusim_runner.py'
$Check = Join-Path $Repo 'scripts\gpusim\check_windows.py'
$Reference = Join-Path $Repo 'scripts\gpusim\windows_sample160_reference.csv'

Write-Host ''
Write-Host 'Step 2 of 4: checking this PC.'
$global:LASTEXITCODE = 1
& $Python $Check --bundle $Bundle --out $OutDir
if ($LASTEXITCODE -ne 0) { Stop-Run 'the check did not pass. Nothing was run.' }

function Invoke-Homes([string]$Out, [string[]]$Extra) {
    for ($Try = 1; $Try -le 6; $Try++) {
        $global:LASTEXITCODE = 1
        & $Python $Runner --bundle $Bundle --out $Out --device auto --resume @Extra
        $script:RunCode = $LASTEXITCODE
        if ($script:RunCode -ne 3) { return }
        if ($Try -lt 6) {
            Write-Host "Trying again with smaller batches ($Try of 5) ..."
            Start-Sleep -Seconds 20
        }
    }
}

Write-Host ''
Write-Host "Step 3 of 4: a sample of $SampleSize homes."
Write-Host 'Do not click inside this window while it runs (if it freezes, press Esc).'
$SampleOut = Join-Path $OutDir "sample$SampleSize"
Invoke-Homes $SampleOut @('--sample', "$SampleSize")
if ($script:RunCode -ne 0) { Stop-Run 'the sample did not finish. Run this again to continue it.' }

if ($SampleSize -eq 160 -and (Test-Path -LiteralPath $Reference)) {
    Write-Host ''
    Write-Host 'Sample compared with the same homes computed on the Mac:'
    $global:LASTEXITCODE = 1
    & $Python $Check --compare (Join-Path $SampleOut 'res.csv') $Reference
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'WARNING: the card and the Mac do not fully agree. Ask before the full run.' -ForegroundColor Yellow
    }
}
if ($SampleOnly) {
    Write-Host ''
    Write-Host "Sample only: done. Results are in $SampleOut"
    exit 0
}

Write-Host ''
Write-Host 'Step 4 of 4: all homes. Keep the PC plugged in.'
Write-Host 'You can stop with Ctrl+C. Running this again continues where it stopped.'
$Answer = Read-Host 'Run all homes now? Type yes and press Enter (anything else stops)'
if ($Answer -ne 'yes') {
    Write-Host 'The full run was not started.'
    exit 0
}
$FullOut = Join-Path $OutDir 'full'
Invoke-Homes $FullOut @()
if ($script:RunCode -ne 0) { Stop-Run 'the run is not finished. Run this again to continue it.' }
Write-Host ''
Write-Host "Finished. Results: $FullOut\res.csv and $FullOut\zones.csv"
exit 0
