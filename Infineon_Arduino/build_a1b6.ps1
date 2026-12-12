param(
    [string]$Cli = "$env:USERPROFILE/AppData/Local/Programs/Arduino IDE/resources/app/lib/backend/resources/arduino-cli.exe",
    [string]$ArduinoData = "$env:USERPROFILE/AppData/Local/Arduino15",
    [string]$SensorLibrary = "$env:USERPROFILE/OneDrive/Documents/Arduino/libraries/TLV493D-A1B6"
)

$ErrorActionPreference = 'Stop'
$work = Join-Path ([IO.Path]::GetTempPath()) ('a1b6-build-' + [guid]::NewGuid())
$null = New-Item -ItemType Directory -Path $work
$localLibrary = Join-Path $work 'TLV493D-A1B6'
Copy-Item -LiteralPath $SensorLibrary -Destination $localLibrary -Recurse

# Expose the cached sensor bits in a copy of the library used only for this build.
$header = Join-Path $localLibrary 'src/Tlv493d.h'
$source = Get-Content -LiteralPath $header -Raw
$declaration = 'Tlv493d_Error_t updateData(void);'
if (-not $source.Contains($declaration)) {
    throw 'The installed Infineon library does not have the expected updateData declaration.'
}
$getter = 'uint8_t getConversionFrameCounter() { return getRegBits(tlv493d::R_FRAMECOUNTER); }'
[IO.File]::WriteAllText($header, $source.Replace($declaration, "$declaration`r`n    $getter"))

$build = Join-Path $work 'build'
$sketch = $PSScriptRoot
$sketchName = 'Infineon_Arduino'
$destination = 'firmware/A1B6_Recovery_v1.hex'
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
    & $Cli compile --fqbn 'Infineon:xmc:kit_xmc_2go_xmc1100_v1:UART=debug' --library $localLibrary --build-path $build $sketch
    if ($LASTEXITCODE -ne 0) {
        throw "Arduino compilation failed with exit code $LASTEXITCODE."
    }
} finally {
    foreach ($name in $original.Keys) {
        [Environment]::SetEnvironmentVariable($name, $original[$name])
    }
}

$output = Join-Path $PSScriptRoot "../release_a1b6/$destination"
$null = New-Item -ItemType Directory -Path (Split-Path -Parent $output) -Force
Copy-Item -LiteralPath (Join-Path $build "$sketchName.ino.hex") -Destination $output
Get-FileHash -LiteralPath $output
