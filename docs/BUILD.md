# Build on Windows

Open PowerShell at the root of the repository.

## Windows logger

Install 64-bit Python 3.12. Launch from source and run the existing tests:

```powershell
py -3.12 -m venv .build-venv
.\.build-venv\Scripts\python.exe -m pip install -r requirements.txt
.\.build-venv\Scripts\python.exe Infineon_TLV.py
.\.build-venv\Scripts\python.exe -m unittest discover -s tests -v
```

To produce `dist\Infineon_Magnetic_Logger_2.exe` with PyInstaller:

```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

## Arduino firmware

1. Install Arduino IDE 2. Under **File → Preferences → Additional boards manager URLs**, add `https://github.com/Infineon/XMC-for-Arduino/releases/latest/download/package_xmc_index.json`. Open **Boards Manager**, search for XMC, and select version **4.1.1**. [Infineon installation instructions](https://xmc-arduino.readthedocs.io/en/latest/installation-instructions.html#integration-in-arduino-ide)
2. In Arduino Library Manager, install **XENSIV 3D Magnetic Sensor TLx493D 1.1.2** for W2B6 and **TLV493D-A1B6 1.0.4** for A1B6. Locate the library directories under the Arduino IDE sketchbook location. The paths below assume `Documents\Arduino`.
3. Run the build commands below. The scripts use **KIT_XMC_2GO_XMC1100_V1** with the debug/PC UART. Both default to the bundled Arduino CLI and standard Windows Arduino data directory. Pass `-Cli` and `-ArduinoData` with your actual paths if you installed them elsewhere.

```powershell
$libraries = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Arduino\libraries'
powershell -ExecutionPolicy Bypass -File .\Infineon_W2B6\build_w2b6.ps1 -SensorLibrary "$libraries\XENSIV_3D_Magnetic_Sensor_TLx493D" -Version v12_rebuild
```

The W2B6 script writes a separately named HEX into `release_w2b6\firmware`.

The A1B6 script patches a temporary copy of the sensor library to expose the conversion frame counter. Run it in a separate working copy if you want to preserve the distributed HEX at `release_a1b6\firmware\A1B6_Recovery_v1.hex`, which the script overwrites.

```powershell
powershell -ExecutionPolicy Bypass -File .\Infineon_Arduino\build_a1b6.ps1 -SensorLibrary "$libraries\TLV493D-A1B6"
```

Program the resulting HEX with the matching board using the [flash instructions](../README.md#choose-and-flash-the-firmware).
