# Job Finder Agent - one-click launcher for Windows.
# Run via "Start Job Finder.cmd". First run sets everything up; later runs just open the dashboard.
#   -CheckOnly   set up / verify everything, then exit without starting the dashboard
#   -NoPrompt    never ask questions (answers "no" to installs and the shortcut)
#   -NoBrowser   start the dashboard without opening a browser window
param(
    [switch]$CheckOnly,
    [switch]$NoPrompt,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root
$Port = 4317
$Url = "http://127.0.0.1:$Port"
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message) { Write-Host "    $Message" -ForegroundColor Green }
function Write-Note([string]$Message) { Write-Host "    $Message" -ForegroundColor Yellow }

function Confirm-Step([string]$Question) {
    if ($NoPrompt) { return $false }
    $answer = Read-Host "$Question [Y/n]"
    return ($answer -eq "" -or $answer -match "^(y|yes)$")
}

function Update-SessionPath {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user"
}

# Returns the command (as an array) for a Python 3.10+, or $null. Skips the Microsoft Store stub.
function Find-Python {
    $candidates = @(@("py", "-3"), @("python"), @("python3"))
    foreach ($candidate in $candidates) {
        $exe = $candidate[0]
        $command = Get-Command $exe -ErrorAction SilentlyContinue
        if (-not $command) { continue }
        if ($command.Source -like "*\WindowsApps\*") { continue }
        $extra = @()
        if ($candidate.Count -gt 1) { $extra = $candidate[1..($candidate.Count - 1)] }
        try {
            $ok = & $exe @extra -c "import sys; print(sys.version_info >= (3, 10))" 2>$null
            if ($ok -eq "True") { return ,$candidate }
        } catch { }
    }
    return $null
}

function Find-Node {
    $command = Get-Command node -ErrorAction SilentlyContinue
    if (-not $command) { return $false }
    try {
        $major = & node -p "process.versions.node.split('.')[0]" 2>$null
        return ([int]$major -ge 18)
    } catch { return $false }
}

function Install-WithWinget([string]$Name, [string]$PackageId, [string[]]$ExtraArgs) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Note "winget isn't available, so $Name can't be installed automatically."
        return $false
    }
    $question = "$Name is needed. Install it now with winget? (this accepts $Name's license)"
    if (-not (Confirm-Step $question)) { return $false }
    $arguments = @("install", "--id", $PackageId, "--exact", "--source", "winget",
                   "--accept-source-agreements", "--accept-package-agreements") + $ExtraArgs
    & winget @arguments
    Update-SessionPath
    return $true
}

function Test-Dashboard {
    try {
        $response = Invoke-WebRequest -Uri "$Url/" -UseBasicParsing -TimeoutSec 2
        return ($response.StatusCode -eq 200)
    } catch { return $false }
}

try {
    Write-Host ""
    Write-Host "  Job Finder Agent" -ForegroundColor White
    Write-Host ""

    # 1. Already running? Just open it.
    if (-not $CheckOnly -and (Test-Dashboard)) {
        Write-Ok "Dashboard is already running. Opening $Url"
        if (-not $NoBrowser) { Start-Process $Url }
        exit 0
    }

    # 2. Python 3.10+
    Write-Step "Checking Python"
    $python = Find-Python
    if (-not $python) {
        if (Install-WithWinget "Python 3.12" "Python.Python.3.12" @("--scope", "user")) { $python = Find-Python }
    }
    if (-not $python) {
        throw "Python 3.10 or newer is required. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this launcher again."
    }
    Write-Ok "Found Python"

    # 3. Node.js 18+
    Write-Step "Checking Node.js"
    if (-not (Find-Node)) {
        if (Install-WithWinget "Node.js LTS" "OpenJS.NodeJS.LTS" @()) { }
    }
    if (-not (Find-Node)) {
        throw "Node.js 18 or newer is required. Install the LTS version from https://nodejs.org/, then run this launcher again."
    }
    Write-Ok "Found Node.js"

    # 4. Private Python environment + packages (re-installed only when requirements.txt changes)
    if (-not (Test-Path $VenvPython)) {
        Write-Step "Creating the project's Python environment (first run only)"
        $pyExtra = @()
        if ($python.Count -gt 1) { $pyExtra = $python[1..($python.Count - 1)] }
        & $python[0] @pyExtra -m venv .venv
        if (-not (Test-Path $VenvPython)) { throw "Could not create the Python environment in .venv" }
    }
    $hashFile = Join-Path $Root ".venv\requirements.sha256"
    $wanted = (Get-FileHash (Join-Path $Root "requirements.txt") -Algorithm SHA256).Hash
    $installed = ""
    if (Test-Path $hashFile) { $installed = (Get-Content $hashFile -Raw).Trim() }
    if ($wanted -ne $installed) {
        Write-Step "Installing Python packages (a minute or two, first run only)"
        & $VenvPython -m pip install --disable-pip-version-check -q -r requirements.txt
        if ($LASTEXITCODE -ne 0) { throw "Installing Python packages failed. Check your internet connection and try again." }
        Set-Content -Path $hashFile -Value $wanted -Encoding ascii
    }
    Write-Ok "Python packages ready"

    # 5. Offline ZIP/city data (~2 MB from census.gov, first run only)
    if (-not (Test-Path (Join-Path $Root "data\geo\2024_Gaz_place_national.txt"))) {
        Write-Step "Downloading ZIP code and city location data (first run only)"
        & $VenvPython -m job_finder_agent.setup_geo
        if ($LASTEXITCODE -ne 0) { Write-Note "Location data download failed; distance filtering will be limited until the next run." }
    }
    Write-Ok "Location data ready"

    # 6. Optional desktop shortcut, offered once
    $shortcutMarker = Join-Path $Root ".venv\shortcut-offered"
    if (-not (Test-Path $shortcutMarker)) {
        if (Confirm-Step "Create a 'Job Finder' shortcut on your desktop?") {
            $shell = New-Object -ComObject WScript.Shell
            $link = $shell.CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "Job Finder.lnk"))
            $link.TargetPath = Join-Path $Root "Start Job Finder.cmd"
            $link.WorkingDirectory = "$Root"
            $link.Description = "Start the Job Finder dashboard"
            $link.IconLocation = "$env:SystemRoot\System32\imageres.dll,-1024"
            $link.Save()
            Write-Ok "Shortcut created"
        }
        Set-Content -Path $shortcutMarker -Value "offered" -Encoding ascii
    }

    if ($CheckOnly) {
        Write-Ok "Everything is set up."
        exit 0
    }

    # 7. Start the dashboard (the server opens your browser)
    Write-Host ""
    Write-Host "  Dashboard: $Url" -ForegroundColor White
    Write-Host "  Keep this window open while you use it. Close it to stop." -ForegroundColor Gray
    Write-Host ""
    $serverArgs = @("web\server.js")
    if ($NoBrowser) { $serverArgs += "--no-open" }
    & node @serverArgs
    exit $LASTEXITCODE
}
catch {
    Write-Host ""
    Write-Host "Something went wrong:" -ForegroundColor Red
    Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
    Write-Host ""
    exit 1
}
