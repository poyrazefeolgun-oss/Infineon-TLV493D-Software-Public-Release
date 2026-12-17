# Set up and use the Windows logger

**[Download Logger 2.5 for Windows (.exe)](https://github.com/poyrazefeolgun-oss/Infineon-TLV493D-Software-Public-Release/raw/refs/heads/main/Windows/Infineon_Magnetic_Logger_2.exe)**

The [Windows folder](../Windows) includes the app for both boards. Extract the ZIP before opening the EXE.

## Choose and flash the firmware

If your board already streams measurements in the logger, skip to [Measure and record](#measure-and-record). For a new setup or a firmware update, download the HEX that matches the model printed on your board.

| Board | Firmware download | Mode in Logger 2.5 |
| --- | --- | --- |
| TLE493D-W2B6 2GO v1.0, sensor address A0 | [W2B6 Measurement v12 (.hex)](https://github.com/poyrazefeolgun-oss/Infineon-TLV493D-Software-Public-Release/releases/latest/download/W2B6_Measurement_v12_XMC_core_4.1.1.hex) | `TLE493D-W2B6` |
| TLV493D-A1B6 | [A1B6 Recovery v1 (.hex)](https://github.com/poyrazefeolgun-oss/Infineon-TLV493D-Software-Public-Release/releases/latest/download/A1B6_Recovery_v1.hex) | `TLV493D-A1B6` |

1. Close the logger and any serial monitor. Plug in the board over USB and install the Windows J-Link Software and Documentation Pack, including its USB driver. [SEGGER downloads](https://www.segger.com/downloads/jlink/)
2. Open J-Flash Lite. Select **XMC1100-0064**, **SWD**, and **1000 kHz**. Select the matching HEX file under **Data File**.
3. Click **Program Device** and confirm successful programming and verification. Close J-Flash Lite.
4. Check **Ports (COM & LPT)** in Windows Device Manager for the board's COM port. Recheck the port after reconnecting the board.

## Measure and record

1. Connect the board by USB and run `Infineon_Magnetic_Logger_2.exe`.
2. Select the board mode and its COM port. Click **MEASURE** and wait for **Live**.
3. Click **START RECORDING**, choose a CSV destination, and click **STOP RECORDING** when finished.

**Magnitude** displays √(X² + Y² + Z²) in mT using the latest sample. It updates even while the plots are paused. CSV files still contain only the device timestamp and X, Y and Z values.

## Recording settings and troubleshooting

Choose **200 Hz** (the default), **100 Hz**, **Up to 1,000 Hz**, or **Full incoming stream** before clicking **MEASURE**. The rate setting selects samples on the PC. The sensor and serial link run at their configured rates. The A1B6 mode also accepts the original 17-byte firmware.

Use **Reconnect** to reopen the COM port. An active recording file stays open during the reconnect.

The CSV has `Micros`, `X_mT`, `Y_mT`, and `Z_mT` columns. `Micros` is the original device timestamp. The corresponding `<name>.csv.events.jsonl` logs interruptions and records the affected CSV rows. W2B6 also reports missing packet sequence numbers and sensor errors. Application diagnostics are at `%LOCALAPPDATA%\BioIRL\MagneticLogger\diagnostics.log`.

The plot offers 5, 10, 30, and 60 second windows with a shared scale. **Pause plot** freezes the traces while the readouts and recording continue. The logger remembers profiles by USB serial number after it receives valid data.

If the COM port appears but the logger stays offline, verify the selected mode and firmware, then close other apps using the same port. For a first bench check, record for 15 minutes and inspect the CSV companion event log for resets, reconnects, gaps, and sensor errors.

[Back to downloads](../README.md)
