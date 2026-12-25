# NITIS v0.3 — vendor bench (experimental)

This version is intentionally read-only. Host wire-format tests and firmware
compilation do not prove target electrical compatibility. A successful v0.1
GP0–GP1 physical loopback was reported by the maintainer. Repeat it with v0.3
before connecting any new target. No proprietary loader, chip key, unlock,
flash erase/program or automatic voltage/power controls are included.

## Before connecting
Disconnect power before wiring. Remove loopback jumper. Use a separate target
supply, common GND, verified I/O voltage and suitable translation/isolation.
A multimeter cannot identify all transient voltage or pin functions. Do not
connect any unknown pad, USB VBUS, battery pad or audio output to Pico GPIO.
GPIO CEN uses a LOW / high-impedance output, never a driven HIGH. Use a
verified safe external pullup and protected open-drain interface. Keep the
target disconnected from other potential bus masters during SPI access.
Do not assume pinouts of different A9 revisions or JieLi chips are identical.

## BK7252 A9 (including board marked 7252N)
Use UART first: GP0 (physical 1) → confirmed UART2 RX, GP1 (physical 2)
← confirmed UART2 TX, GND → GND. GP20 (physical 26) is OPTIONAL protected
CEN reset. The TX and RX pads near the crystal in a photo are candidates;
verify which actual UART they lead to and measure voltage before connection.
With Pico connected to NITIS, choose Vendor engines, Arm, BK7252/BK7238 UART,
then Enter + identify. If CEN is not wired, power-cycle the target immediately
during the 3.5 s link window. If it fails, SAFE and check wiring; no random
strap guessing. Select CEN only with verified circuitry. Expected result:
exact vendor link ACK followed by a plausible flash JEDEC. A JEDEC ID
identifies the flash, not the MCU. BK7238 compatibility is experimental.

```bat
py -3 host\cli.py --port COM11 --confirm-3v3 bk-id
py -3 host\cli.py --port COM11 --confirm-3v3 bk-backup a9-original.bin --size 0x200000
```
Replace size with the detected capacity. Full 4 KiB sector reads, two passes,
validate length, status, address, UART overflow and JEDEC, SHA-256. No
automatic retries. Partial file retained on failure; use a new filename
(or move the old partial). FAT/exFAT may lack hardlinks, so use NTFS or ext4
for final no-clobber publication. At 115200 UART the 2 MiB minimum wire time
for two passes is roughly 6 minutes plus transaction overhead.

### Optional BK7252 SPI entry
Only when all physical pads are positively identified (not necessary for
UART). BK7252 UART and SPI modes are distinct, not simultaneous.

| Pico GPIO | BK7252 documented signal |
|---|---|
| GP16 | GPIO23 / TDO / MISO |
| GP17 | GPIO21 / TMS / CS# |
| GP18 | GPIO20 / TCK / CLK |
| GP19 | GPIO22 / TDI / MOSI |
| GP20 | CEN, protected open-drain, external pull-up |
| GND | GND |

Starts mode 0 at 40 kHz, performs bounded reset and handshake on Pico,
validates two matching plausible RDID responses, leaves SPI read-only.
Desktop profile BK7252 SPI boot mode (confirm CEN), or `bk-spi-id` and
`bk-spi-backup a9-spi.bin --size 0x200000`. SPI entry remains slow deliberately.
Web also supports this entry + ordinary SPI read/verify UI (enter the
detected capacity yourself). No auto-discovery or hardware proof yet.

## WCH CH592F — direct PC USB ISP
Use the board's documented USB ISP/BOOT entry; don't guess a strap. USB cable
goes to the PC, not Pico. Confirm the actual board variant from its manual.
The native desktop's WCH USB identify (or `py -3 host\cli.py wch-id`) sends
only identify A1 on the known USB ISP VID/PID, requires one device, checks
reply status/length, and shows raw chip/family IDs. On Windows use the
appropriate libusb-compatible driver on that specific ISP interface only
if needed; never replace drivers on unrelated devices. On Linux USB
permissions may be needed. No configuration/key/erase commands and no flash
backup support through this ISP adapter yet.

## JieLi — USB_KEY and PC-side INQUIRY
The red V1359 audio module photo does not establish a specific SoC variant.
Read the chip marking and verify actual USB D+/D- route, voltage and
documented entry. Some modules support other entry methods; USB_KEY is
not universal. Pico's native USB is reserved for N1, not USB host.

GP8 (physical 11): D+ clock; GP9 (physical 12): D− data. Use a protected
open-drain interface preserving low/release semantics and suitable external
pull-ups. Never drive the target D+/D− directly against an active USB host,
or apply VBUS to GPIO. Power separately, isolate USB data with a suitable
break-before-make USB switch; high speed USB requires appropriate routing.
The PIO generates the 16-bit key MSB-first with nominal 50 kHz clock; timing,
polarity and ACK width need validation with a scope/logic analyzer.
The target may need a power cycle during the key window. Candidate ACK is
both lines low for at least 600 us after an observed released-high state.
Pico releases both lines on completion. Promptly hand off target data to PC
USB (manual switching may miss the ROM's timing window). USB enumeration
and SCSI INQUIRY, not just GPIO ACK, establish UBOOT identity.

Desktop: Vendor engines → JieLi USB_KEY → Enter + identify. If the target
enumerates as a new USB disk, check its exact drive path (e.g. E:), **do not
format it**; use JL INQUIRY (Windows). The probe issues only standard SCSI
INQUIRY and rejects non-BR-family / non-UBOOT1.00 or UBOOT2.00 results.
May require elevated rights specifically for the selected device.
CLI:
```bat
py -3 host\cli.py --port COM11 --confirm-3v3 jl-key
py -3 host\cli.py jl-inquiry "\\.\E:"
```
UBOOT1.00 needs a compatible RAM loader from the matching SDK; UBOOT2.00
still needs validation of its flash protocol. Neither is bundled, loaded
automatically, nor supported for flash read/write yet. Follow upstream
documentation with the exact chip and legitimate loader before proceeding.

## Technical references
- Beken UART packet layouts: https://github.com/tiancj/hid_download_py
- BK7252 UART2: https://github.com/Apache02/a9-hello-world
- BK7252 SPI mode: https://github.com/Apache02/bk7252-cam/blob/main/docs/hardware/flash_spi_mode.md
- WCH ISP protocol: https://github.com/ch32-rs/wchisp
- JieLi USB boot research: https://github.com/kagaimiq/jl-uboot-tool
- WCH CH592 SDK: https://github.com/openwch/ch592

These implementations are fresh GPL-2.0-only code based on public wire
protocol observations. No external vendor loader binaries are redistributed.
