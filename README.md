# Bio-IRL Infineon Magnetic Field Logger

Logger 2.4 displays and records three-axis magnetic field measurements from an Infineon TLE493D-W2B6 2GO v1.0 or TLV493D-A1B6 setup on Windows.

Download `Infineon_Magnetic_Logger_2.exe` and the HEX file for your board from [GitHub Releases](https://github.com/poyrazefeolgun-oss/Infineon-TLV493D-Software-Public-Release/releases/latest).

## Choose and flash the firmware

| Board | Measurement firmware | Mode in Logger 2.4 |
| --- | --- | --- |
| TLE493D-W2B6 2GO v1.0, sensor address A0 | [W2B6 Measurement v12](release_w2b6/firmware/W2B6_Measurement_v12_XMC_core_4.1.1.hex) | `TLE493D-W2B6` |
| TLV493D-A1B6 | [A1B6 Recovery v1](release_a1b6/firmware/A1B6_Recovery_v1.hex) | `TLV493D-A1B6` |

The A1B6 mode also reads the original 17-byte firmware, so a working original A1B6 setup can keep its existing firmware. Match the firmware to the sensor model printed on the board.

1. Close the logger and any serial monitor. Plug in the board over USB and install the Windows J-Link Software and Documentation Pack, including its USB driver. [SEGGER downloads](https://www.segger.com/downloads/jlink/)
2. Open J-Flash Lite. Select **XMC1100-0064**, **SWD**, and **1000 kHz**. Select the matching HEX file under **Data File**.
3. Click **Program Device** and confirm successful programming and verification. Close J-Flash Lite.
4. Check **Ports (COM & LPT)** in Windows Device Manager for the board's COM port. Recheck the port after reconnecting the board.

## Measure and record

1. Run `Infineon_Magnetic_Logger_2.exe`. Select the board mode and COM port.
2. Choose **200 Hz** (the default), **100 Hz**, **Up to 1,000 Hz**, or **Full incoming stream** for the saved and plotted samples. These settings select incoming samples on the PC. The sensor and serial link run at their configured rates.
3. Click **MEASURE** and wait for **Live**. If measurements have previously worked, **Reconnect** can reopen the COM port while keeping the active recording file open.
4. Click **START RECORDING**, choose a CSV destination, and click **STOP RECORDING** when finished.

The CSV has `Micros`, `X_mT`, `Y_mT`, and `Z_mT` columns. `Micros` is the original device timestamp. The corresponding `<name>.csv.events.jsonl` logs interruptions and records the affected CSV rows. W2B6 also reports missing packet sequence numbers and sensor errors. Application diagnostics are at `%LOCALAPPDATA%\BioIRL\MagneticLogger\diagnostics.log`.

The plot offers 5, 10, 30, and 60 second windows with a shared scale. **Pause plot** freezes the traces while the readouts and recording continue. The logger remembers profiles by USB serial number after it receives valid data.

If the COM port appears but the logger stays offline, verify the selected mode and firmware, then close other apps using the same port. For a first bench check, record for 15 minutes and inspect the CSV companion event log for resets, reconnects, gaps, and sensor errors.

## Build and test

See the [build guide](docs/BUILD.md) for Python setup, rebuilding the Windows executable, and compiling both Arduino sketches.
