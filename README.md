# Bio-IRL Infineon Magnetic Field Logger

Logger 2.5 shows X, Y, Z and the total field magnitude in mT. The three plots and the CSV format are unchanged.

**[Download Logger 2.5 for Windows (.exe)](https://github.com/poyrazefeolgun-oss/Infineon-TLV493D-Software-Public-Release/raw/refs/heads/main/Windows/Infineon_Magnetic_Logger_2.exe)**

If you downloaded the source ZIP, extract it and open `Windows/Infineon_Magnetic_Logger_2.exe`. No Python installation is needed.

## Get started

1. **Download and open the Windows app.** The same EXE works with both boards.
2. **Connect your board by USB.** If it still needs firmware, use the HEX file for your board below and follow the [flashing instructions](Guides/SETUP.md#choose-and-flash-the-firmware).
3. **Start measuring.** Select your board and COM port in the app, click **MEASURE**, and wait for **Live**. Click **START RECORDING** to save a CSV.

| Your board | Firmware download |
| --- | --- |
| TLE493D-W2B6 2GO v1.0, address A0 | [W2B6 Measurement v12 (.hex)](https://github.com/poyrazefeolgun-oss/Infineon-TLV493D-Software-Public-Release/releases/latest/download/W2B6_Measurement_v12_XMC_core_4.1.1.hex) |
| TLV493D-A1B6 | [A1B6 Recovery v1 (.hex)](https://github.com/poyrazefeolgun-oss/Infineon-TLV493D-Software-Public-Release/releases/latest/download/A1B6_Recovery_v1.hex) |

[Full setup and troubleshooting guide](Guides/SETUP.md) · [All release downloads](https://github.com/poyrazefeolgun-oss/Infineon-TLV493D-Software-Public-Release/releases/latest)

## Folders

| Folder | What’s inside |
| --- | --- |
| [Windows](Windows) | The ready-to-run [Logger 2.5 executable](Windows/Infineon_Magnetic_Logger_2.exe). |
| [Firmware](Firmware) | The two ready-to-flash HEX files, filed by board model. |
| [Guides](Guides) | [Setup](Guides/SETUP.md), [building from source](Guides/BUILD.md), and [publishing updates](Guides/PUBLISH.md). |
| [Source](Source) | [Python logger](Source/Logger), [Arduino sketches](Source/Firmware), build scripts, and tests. |
