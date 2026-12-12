# Build on Windows

Open PowerShell in the folder with the README. If you downloaded **Source code (zip)** from GitHub, extract it first.

## Windows logger

Install 64-bit Python 3.12. From the repository root, open the logger source folder, install the dependencies, and launch the logger.

```powershell
Set-Location Source\Logger
py -3.12 -m venv .build-venv
.\.build-venv\Scripts\python.exe -m pip install -r requirements.txt
.\.build-venv\Scripts\python.exe Infineon_TLV.py
```

From the same folder, run the tests and build the EXE. The build writes `Source\Logger\dist\Infineon_Magnetic_Logger_2.exe`.

```powershell
.\.build-venv\Scripts\python.exe -m unittest discover -s tests -v
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

## Arduino firmware

1. Install Arduino IDE 2. Under **File → Preferences → Additional boards manager URLs**, add `https://github.com/Infineon/XMC-for-Arduino/releases/latest/download/package_xmc_index.json`. Open **Boards Manager**, search for XMC, and select version **4.1.1**. [Infineon installation instructions](https://xmc-arduino.readthedocs.io/en/latest/installation-instructions.html#integration-in-arduino-ide)
2. In Arduino Library Manager, install **XENSIV 3D Magnetic Sensor TLx493D 1.1.2** for W2B6 and **TLV493D-A1B6 1.0.4** for A1B6. Locate the library directories under the Arduino IDE sketchbook location. The paths below assume `Documents\Arduino`.
3. Run the build commands below from the repository root. The scripts use **KIT_XMC_2GO_XMC1100_V1** with the debug/PC UART. Both default to the bundled Arduino CLI and standard Windows Arduino data directory. Pass `-Cli` and `-ArduinoData` with your actual paths if you installed them elsewhere.

```powershell
$libraries = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Arduino\libraries'
powershell -ExecutionPolicy Bypass -File .\Source\Firmware\Infineon_W2B6\build_w2b6.ps1 -SensorLibrary "$libraries\XENSIV_3D_Magnetic_Sensor_TLx493D" -Version v12_rebuild
```

The scripts write their HEX files under `Source\Firmware\build`, with a subfolder for each board.

The A1B6 script patches a temporary copy of the sensor library to expose the conversion frame counter.

```powershell
powershell -ExecutionPolicy Bypass -File .\Source\Firmware\Infineon_Arduino\build_a1b6.ps1 -SensorLibrary "$libraries\TLV493D-A1B6"
```

Program the resulting HEX with the matching board using the [flash instructions](SETUP.md#choose-and-flash-the-firmware).
