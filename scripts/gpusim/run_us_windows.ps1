param(
    [string]$IdfRoot,
    [string]$Cases,
    [string]$OutDir,
    [string]$WeatherDir,
    [string]$Part = '1/1',
    [switch]$SampleOnly,
    [int]$SampleSize = 40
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
if ($IdfRoot) { $IdfRoot = Get-FullPath $IdfRoot } else { $IdfRoot = Join-Path $Repo 'us_idfs' }
if ($Cases) {
    $Cases = Get-FullPath $Cases
} else {
    $Cases = Join-Path $IdfRoot 'cases.csv'
    if (-not (Test-Path -LiteralPath $Cases)) { $Cases = Join-Path $Repo 'openubem\outputs\comparisons\paper_scenario_case_list_2026-10-21.csv' }
}
if ($OutDir) { $OutDir = Get-FullPath $OutDir } else { $OutDir = Join-Path $Repo 'us_results' }
if ($WeatherDir) { $WeatherDir = Get-FullPath $WeatherDir }
if ($Part -notmatch '^\d+/\d+$') { Stop-Run '-Part must look like 2/4.' }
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
if (-not (Test-Path -LiteralPath $IdfRoot)) { Stop-Run "no IDF folder at $IdfRoot. Copy it there, or use -IdfRoot." }
if (-not (Test-Path -LiteralPath $Cases)) { Stop-Run "no case list at $Cases. Use -Cases." }

Write-Host ''
Write-Host 'Step 1 of 4: installing the program (first time: about 2 GB of downloads).'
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
$Runner = Join-Path $Repo 'scripts\gpusim\us_gpusim_runner.py'

Write-Host ''
Write-Host 'Step 2 of 4: checking the graphics card.'
$global:LASTEXITCODE = 1
& $Python -c "import sys; sys.path.insert(0, '.'); from scripts.gpusim import card_tools as c; p = c.card_problem(); print(p or 'Card is ready.'); sys.exit(1 if p else 0)"
if ($LASTEXITCODE -ne 0) { Stop-Run 'the card check did not pass. Nothing was run.' }

$Common = @('run', '--idf-root', $IdfRoot, '--cases', $Cases, '--device', 'cuda', '--part', $Part, '--resume')
if ($WeatherDir) { $Common += @('--weather-dir', $WeatherDir) }

function Invoke-Cases([string]$Out, [string[]]$Extra) {
    for ($Try = 1; $Try -le 6; $Try++) {
        $global:LASTEXITCODE = 1
        & $Python $Runner @Common --out-dir $Out @Extra
        $script:RunCode = $LASTEXITCODE
        if ($script:RunCode -ne 3) { return }
        if ($Try -lt 6) {
            Write-Host "Trying again with smaller batches ($Try of 5) ..."
            Start-Sleep -Seconds 20
        }
    }
}

function Test-ResultsCsv([string]$Dir, [bool]$AllowFailed) {
    $ResultsPath = Join-Path $Dir 'results.csv'
    if (-not (Test-Path -LiteralPath $ResultsPath)) {
        Stop-Run "results.csv is missing in $Dir. Inspect $Dir\not_ok.csv."
    }
    $Rows = @(Import-Csv -LiteralPath $ResultsPath)
    $OkRows = @($Rows | Where-Object { $_.status -eq 'ok' })
    $FailedRows = @($Rows | Where-Object { $_.status -eq 'failed' })
    if ($OkRows.Count -eq 0) {
        Stop-Run "no ok rows in $ResultsPath. Inspect $Dir\not_ok.csv."
    }
    if (-not $AllowFailed -and $FailedRows.Count -gt 0) {
        Stop-Run "$($FailedRows.Count) failed row(s) in $ResultsPath. Inspect $Dir\not_ok.csv."
    }
}

$PartName = $Part -replace '/', '_of_'
Write-Host ''
Write-Host "Step 3 of 4: a sample of $SampleSize buildings."
Write-Host 'Do not click inside this window while it runs (if it freezes, press Esc).'
$SampleOut = Join-Path $OutDir "sample${SampleSize}_part_$PartName"
Invoke-Cases $SampleOut @('--sample', "$SampleSize")
if ($script:RunCode -ne 0) { Stop-Run "the sample did not finish. Inspect $SampleOut\not_ok.csv." }
Test-ResultsCsv $SampleOut $false
$Reference = Join-Path $IdfRoot 'sample40_reference.csv'
if ($SampleSize -eq 40 -and (Test-Path -LiteralPath $Reference)) {
    Write-Host ''
    Write-Host 'Sample compared with the same buildings computed on the Mac:'
    $Check = Join-Path $Repo 'scripts\gpusim\check_windows.py'
    $global:LASTEXITCODE = 1
    & $Python $Check --compare-us (Join-Path $SampleOut 'results.csv') $Reference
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
Write-Host "Step 4 of 4: all cases of part $Part. Keep the PC plugged in."
Write-Host 'You can stop with Ctrl+C. Running this again continues where it stopped.'
$Answer = Read-Host 'Run now? Type yes and press Enter (anything else stops)'
if ($Answer -ne 'yes') {
    Write-Host 'The full run was not started.'
    exit 0
}
$FullOut = Join-Path $OutDir "part_$PartName"
Invoke-Cases $FullOut @()
if ($script:RunCode -ne 0) { Stop-Run "the run is not finished. Inspect $FullOut\not_ok.csv." }
Test-ResultsCsv $FullOut $true
Write-Host ''
Write-Host "Finished. Results: $FullOut\results.csv, cases without a result: $FullOut\not_ok.csv"
exit 0
