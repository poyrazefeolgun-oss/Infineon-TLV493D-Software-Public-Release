param(
    [string]$Cli = "$env:USERPROFILE/AppData/Local/Programs/Arduino IDE/resources/app/lib/backend/resources/arduino-cli.exe",
    [string]$ArduinoData = "$env:USERPROFILE/AppData/Local/Arduino15",
    [string]$SensorLibrary = "$env:USERPROFILE/OneDrive/Documents/Arduino/libraries/XENSIV_3D_Magnetic_Sensor_TLx493D",
    [string]$Version = 'v12'
)

$ErrorActionPreference = 'Stop'
if ($Version -notmatch '^v[0-9]+(?:_[a-zA-Z0-9_]+)?$') {
    throw 'Use a version such as v12_rebuild.'
}
$output = Join-Path $PSScriptRoot "../release_w2b6/firmware/W2B6_Measurement_${Version}_XMC_core_4.1.1.hex"
if (Test-Path -LiteralPath $output) {
    throw "A firmware image already exists at $output. Choose a new version."
}

$work = Join-Path ([IO.Path]::GetTempPath()) ('w2b6-build-' + [guid]::NewGuid())
$null = New-Item -ItemType Directory -Path $work
$settings = @{
    ARDUINO_DIRECTORIES_DATA = $ArduinoData
    ARDUINO_DIRECTORIES_USER = $work
    ARDUINO_DIRECTORIES_DOWNLOADS = $work
}
$original = @{}
try {
    foreach ($name in $settings.Keys) {
        $original[$name] = [Environment]::GetEnvironmentVariable($name)
        [Environment]::SetEnvironmentVariable($name, $settings[$name])
    }
    $build = Join-Path $work 'build'
    & $Cli compile --fqbn 'Infineon:xmc:kit_xmc_2go_xmc1100_v1:UART=debug' --library $SensorLibrary --build-path $build $PSScriptRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Arduino compilation failed with exit code $LASTEXITCODE."
    }
    $null = New-Item -ItemType Directory -Path (Split-Path -Parent $output) -Force
    Copy-Item -LiteralPath (Join-Path $build 'Infineon_W2B6.ino.hex') -Destination $output
    Get-FileHash -LiteralPath $output
} finally {
    foreach ($name in $original.Keys) {
        [Environment]::SetEnvironmentVariable($name, $original[$name])
    }
}
