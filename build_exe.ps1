param(
    [string]$PythonExe = "",
    [switch]$SkipInstall,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$VenvPath = Join-Path $ProjectRoot ".build-venv"
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"

function Invoke-Checked {
    param(
        [string]$Executable,
        [string[]]$Arguments
    )

    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed: $Executable $($Arguments -join ' ')"
    }
}

if (-not (Test-Path $VenvPython)) {
    if ($PythonExe) {
        if (-not (Test-Path $PythonExe)) {
            throw "Python executable not found: $PythonExe"
        }
        Invoke-Checked $PythonExe @("-m", "venv", $VenvPath)
    } elseif (Get-Command py -ErrorAction SilentlyContinue) {
        Invoke-Checked "py" @("-3", "-m", "venv", $VenvPath)
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        Invoke-Checked "python" @("-m", "venv", $VenvPath)
    } else {
        throw "Python 3 was not found. Install Python 3.11+ or run with -PythonExe C:\path\to\python.exe."
    }
}

if (-not $SkipInstall) {
    Invoke-Checked $VenvPython @("-m", "pip", "install", "--upgrade", "pip")
    Invoke-Checked $VenvPython @("-m", "pip", "install", "-r", (Join-Path $ProjectRoot "requirements-build.txt"))
}

if ($Clean) {
    foreach ($folder in @("build", "dist")) {
        $path = Join-Path $ProjectRoot $folder
        if (Test-Path $path) {
            Remove-Item -LiteralPath $path -Recurse -Force
        }
    }
}

Push-Location $ProjectRoot
try {
    Invoke-Checked $VenvPython @("-m", "PyInstaller", "--noconfirm", "--clean", "Infineon_TLV_Logger.spec")
} finally {
    Pop-Location
}

$ExePath = Join-Path $ProjectRoot "dist\Infineon_Magnetic_Logger_2.exe"
Write-Host ""
Write-Host "Build complete: $ExePath"
Write-Host "Distribute this EXE to Windows PCs that need to run the logger."

