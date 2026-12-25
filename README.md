# NITIS — Reincarnating Silicon

A programmable, open hardware workbench for reviving forgotten electronics.

**Pico 2 W (RP2350) · USB serial bridge · GPIO commander · bounded boot sequences · SPI NOR reader · Python/JavaScript API · Web/PWA · native Windows/Linux desktop**

> Silicon never dies. It waits to be understood.

## v0.3 — vendor protocol bench preview

| Capability | State |
| --- | --- |
| N1 binary request/reply, COBS, CRC16, bounded payload | Host tests pass |
| Manual 3.3 V arm, SAFE, 5 s lease, pin allowlist | Host fake-HAL tests pass |
| UART0 bridge, binary TX/RX, 16 KiB interrupt-driven RX ring | v0.1 physical loopback reported; v0.3 retest pending |
| GPIO input/low/high/sample, bounded GPIO sequences | Implemented, physical validation pending |
| SPI0 JEDEC, SFDP, 24-bit NOR reads; host two-pass backup | Implemented, physical validation pending |
| Web Serial workbench and offline cache | Implemented, JS codec tests; browser/device integration pending |
| Native Tk desktop and Python CLI | Implemented, API tests; GUI/device integration pending |
| BK7252 / BK7238 UART | Experimental link + JEDEC + verified read-only backup |
| BK7252 SPI boot mode | Experimental on-device reset/handshake, NOR read |
| WCH CH592F | Direct PC USB ISP identify only |
| JieLi | PIO USB_KEY + Windows PC SCSI INQUIRY; no flash loader |
| Terminal | Dark green console, history, timestamp, HEX, copy/save RX, counters, desktop find |
| SPI erase/write, NAND OOB/ECC, parallel flash, SWD/JTAG, I2C, DMA fast SPI engine, Wi-Fi | Not implemented |

**No vendor hardware results are implied by passing host tests.**

See [Vendor bench / wiring / CLI](docs/VENDOR-BENCH.md) for A9, WCH and JieLi before connecting a target.  This is a new implementation, not a direct port of UniFlash and not a modified copy of the initial experimental sketch. Arduino-Pico is an external build dependency. Existing firmware on a target is never erased by an N1 built-in command in this release.

## Quick start: Pico 2 W + Arduino IDE

1. Arduino IDE 2.x → Preferences → Additional Boards Manager URLs:

   `https://github.com/earlephilhower/arduino-pico/releases/download/global/package_rp2040_index.json`

2. Install Raspberry Pi Pico/RP2040/RP2350 by Earle F. Philhower III, version **6.5.0** (the CI target).
3. Open `firmware/NITIS/NITIS.ino`. Select **Raspberry Pi Pico 2 W** (FQBN `rp2040:rp2040:rpipico2w`). Default USB CDC, default CPU clock within RP2350 spec; no overclock.
4. With no target attached, use BOOTSEL + USB for the first Upload, then reconnect normally. Close the Arduino Serial Monitor.
5. From the repository root on Windows:

   ```bat
   py -3 -m pip install -r host\requirements.txt
   py -3 host\cli.py --port COM8 info
   py -3 host\cli.py --port COM8 status
   ```

   Replace COM8 with NITIS's actual USB COM port. It is **not** the target USB-UART adapter's COM port. On Linux use `python3` and the relevant `/dev/ttyACM*` (serial permissions may be needed).
6. Start the desktop workbench:

   ```bat
   py -3 host\desktop.py
   ```

   Or serve the Web/PWA locally:

   ```bat
   py -3 -m http.server 8000 --directory web
   ```

   Open **http://localhost:8000** in Chrome/Edge. Connect USB, select NITIS, check its information. Web Serial needs a secure context (HTTPS or localhost). Offline caching is available after the first successful load; browser installability depends on platform/browser. Close other serial applications before connecting.

The USB port carries N1 binary packets, not a human CLI. Use the included client, not Arduino Serial Monitor. No serial operation arms the hardware automatically.

### Build with CLI

```sh
arduino-cli config add board_manager.additional_urls https://github.com/earlephilhower/arduino-pico/releases/download/global/package_rp2040_index.json
arduino-cli core update-index
arduino-cli core install rp2040:rp2040@6.5.0
arduino-cli compile --fqbn rp2040:rp2040:rpipico2w --output-dir build firmware/NITIS
```

See [CI](.github/workflows/ci.yml) for firmware build and host checks. [Desktop workflow](.github/workflows/desktop.yml) builds an executable on Windows and Linux when run. Artifacts are previews, not stable releases.

## Physical harness and first test

Disconnect the target before changing wiring. **Never connect 5 V UART, unknown-voltage pins, or a powered in-circuit flash bus directly to Pico.** This version relies on a manual voltage confirmation; there is no Vref measurement hardware or target power control in firmware. External voltage translation, series protection, isolation/OE and power switching are required where appropriate.

| Pico GPIO | Physical header | Function |
| --- | ---: | --- |
| GP0 | 1 | UART0 TX → target RX |
| GP1 | 2 | UART0 RX ← target TX |
| GND | 3 (or other GND) | Common reference |
| GP2 | 4 | First GPIO bench test |
| GP3 | 5 | GPIO |
| GP6–GP15 | 9–20 (GND gaps at 13,18) | GPIO / future control |
| GP16 | 21 | SPI0 MISO ← NOR DO |
| GP17 | 22 | SPI0 CS → NOR /CS (external pull-up to target Vref recommended) |
| GP18 | 24 | SPI0 SCK |
| GP19 | 25 | SPI0 MOSI → NOR DI |
| GP20, GP21 | 26, 27 | GPIO / possible reset and boot via protected driver |

GP4/5 reserved for future I2C; GP26 reserved for future protected Vref measurement. Internal/reserved pins not available. No VBUS, VSYS, or output supply control. Pico only releases pins managed by NITIS; external circuitry must hold target control signals in safe states.

First test: GP2 → 330 Ω–1 kΩ resistor → LED anode, LED cathode → GND. No other target attached. In PowerShell/cmd:

```bat
py -3 host\cli.py --port COM8 --confirm-3v3 sequence profiles\bench-blink.json
```

Expected two slow pulses (250 ms phases), then GP2 input. A multimeter can also measure GP2 via the desktop workbench; armed GPIO will return to input after the lease expires. This expectation is not a measured result.

### UART bridge

Use only a confirmed 3.3 V-compatible UART and cross TX/RX. Do not connect power pins between boards unless using a separately designed power circuit.

```bat
py -3 host\cli.py --port COM8 --confirm-3v3 uart --baud 115200 --eol cr
```

Line input, continuous RX, Ctrl+C or EOF to leave. GUI provides CR/LF/CRLF and hexadecimal TX. For F660 use its already verified 115200 8N1 console; NITIS does not automatically enter U-Boot or execute boot commands. UART ring overflow is reported; hardware FIFO overruns are not counted yet, and capture is not guaranteed lossless at high baud. Use the binary Python API for raw capture.

### SPI NOR backup

Use an isolated, powered standalone **3.3 V-compatible** SPI NOR, not a flash chip competing with an active MCU. Confirm the part's capacity/address mode from its datasheet and use suitable pull-ups for /CS, /WP, /HOLD as required by the chip. Do not use 1.8 V parts directly. Read JEDEC first:

```bat
py -3 host\cli.py --port COM8 --confirm-3v3 spi-id
py -3 host\cli.py --port COM8 --confirm-3v3 sfdp
py -3 host\cli.py --port COM8 --confirm-3v3 backup chip.bin --size 0x200000
```

The size here is **only an example for a verified 2 MiB chip**, not automatic detection. NITIS checks a plausible JEDEC ID and range ≤16 MiB, reads all bytes, repeats the full read and compares each chunk. It prints SHA-256 on success. Python writes a new .partial, then publishes via a no-clobber hard link on filesystems that support it (NTFS/ext4); on FAT/exFAT, keep the verified .partial and copy/rename manually after checking the result. Existing files are not overwritten. Repeated reads do not prove a valid restorable image if wiring, address mode or selected capacity is wrong. There is no restore/erase/write operation in v0.3.

## Script/API

```python
import sys
sys.path.insert(0, "host")
from nitis import Device

with Device("COM8") as d:
    print(d.info())
    d.arm(confirmed_3v3=True)  # only after a real voltage/wiring check
    print(d.sequence([
        {"op":"mode","pin":2,"mode":"low"},
        {"op":"wait","ms":100},
        {"op":"mode","pin":2,"mode":"input"},
        {"op":"sample","pin":2},
    ]))
```

Host scripts can compose calls and vendor protocol adapters. Device sequence engine is bounded to 64 instructions, 250 ms per wait, 1000 ms total waits; no arbitrary Python, file or network access. GPIO LOW/release emulates a software open-drain control only on circuits verified suitable; hardware open-drain/level-shift protection is recommended. Generic sequence delay is millisecond-scale; the fixed JL key uses PIO, not a general nanosecond sequence engine. SAFE actions occur after at most the active bounded operation/USB handling, not an electrical emergency stop.

## Development

- [N1 protocol](docs/PROTOCOL.md)
- [Architecture / vendor port plan](docs/ARCHITECTURE.md)
- [Target profile registry](profiles/targets.json)
- [Hardware validation checklist](docs/HARDWARE_TEST.md)

```sh
g++ -std=c++17 -Wall -Wextra -Werror -I firmware/NITIS tests/test_core.cpp -o /tmp/nitis-test
/tmp/nitis-test
python3 -m unittest discover -s tests -v
node tests/test_web.mjs
```

GPL-2.0-only; see LICENSE. UniFlash is the inspiration; no UniFlash code is bundled. Do not commit firmware dumps, private credentials, vendor binaries, or compatibility-uncertain SDK code. Hardware access must be authorized.
