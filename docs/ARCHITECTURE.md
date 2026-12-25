# Architecture and target integration

NITIS uses a layered clean implementation:

- **Protocol**: N1 framing and CRC. Same wire contract tested in C++, Python, JavaScript.
- **Controller**: portable command decoder, state and bounds checks, disarm lease, GPIO allowlist, generic bounded sequence.
- **HAL**: RP2350 / Arduino-Pico native SDK peripheral calls. Current implementation uses core 0, interrupt-driven UART RX and PIO for the experimental JL USB_KEY. I2C, DMA SPI and multicore scheduling remain future changes.
- **Hosts**: Python serial API / CLI / Tk desktop and browser Web Serial API. No proprietary vendor tools included.
- **Profiles**: portable metadata documents entry/transport and validation status. In future, bind board-specific straps and driver object to a verified physical voltage/pin map. Never treat a family-level profile as a board pinout.

## Vendor entry / protocol (v0.3 bench; see VENDOR-BENCH.md)

1. First establish stable USB-UART and GPIO loopback on Pico 2 W. Measure reset/CEN/BOOT timing on a known target.
2. BK7252 A9 – [reference](https://github.com/Apache02/a9-hello-world). UART2 and power-cycle entry are reported, confirm PCB-specific pads and waveform. Implement a separately tested request/response driver and image layout; do not assume BK7238 equivalence.
3. BK7238 – [XH-WB3S reference](https://docs.libretiny.eu/boards/xh-wb3s/). UART1 boot download with reset/power-cycle; use verified CEN release driver. Capture and validate handshake with a known-good tool; add identification then backup, only later guarded programming.
4. CH592F – [WCH SDK](https://github.com/openwch/ch592). Establish USB ISP support for the exact board/package. Boot strap must be discovered from board docs. Pico 2 W native USB controller is already connected to PC as device; cannot simultaneously use that port as host to CH592. Consider separate USB host controller or PC direct USB. Do not route full USB signaling through generic level shifter.
5. JL AC6965A – [community USB_KEY documentation](https://github.com/kagaimiq/jl-uboot-tool/blob/main/docs/how-to-enter-uboot.md). Need a protected USB D+/D- switching/entry circuit, precise generated waveform and actual USB host connection. PIO research alone is not a USB programmer. Confirm device-specific bootrom handshake and image format before enabling any writes.
6. ZTE F660 – terminal via UART; NAND dump requires separate target-side driver/software with ECC/OOB and bad-block rules. NOR reader cannot read raw NAND.

## Expansion hardware direction (not a finished electrical design)

- Power target independently, common ground where appropriate; use protected reference divider on ADC (future GP26), comparator/power-good, load switch with current limit and no backfeed.
- Add hardware-disabled-by-default output enable. Select level translator for direction, voltage, bandwidth (e.g. direction-controlled push-pull SPI/UART; bidirectional open-drain I2C); do not use generic BSS138 I2C translators for high-speed push-pull SPI by assumption. Check datasheets and absolute limits. Never drive signals into an unpowered target.
- Parallel flash expander: external configurable address drivers/latches, bidirectional data bus, dedicated CE/OE/WE controls and independent OE gating. GPIO availability does not make Pico a direct 5 V programmer. Separate Vpp circuit needed only for verified devices requiring it, with hardware interlock. Address/data mapping, erase algorithms and timing must be device-specific.
- PIO/DMA driver: resource ownership, no double relocation of PIO JMP targets, explicit state-machine/DMA teardown, hardware completion rather than FIFO-empty, timing based on actual clock; use supported RP2350 clock. Only after verified loopback add high-rate capture or flash transfers.

## Development phases

- v0.2: structured JEDEC/SFDP parser and capacity limits, CRC/hash backup manifest, physical NOR tests; only then guarded erase/write with page/sector boundary and readback checks.
- v0.3: experimental BK UART and SPI read-only adapters, direct PC WCH identify, JL USB_KEY and SCSI inquiry; physical vendor tests pending.
- v0.4: richer profile-driven UI, device scripts and API fixtures, native packaging and Arduino upload integration.
- v0.5: PIO/DMA bounded precision pulses, logic analyzer, I2C and SWD/JTAG.
- v0.6: parallel flash board/schematic, adapters and per-chip electrical verification.

Source licensing: NITIS original code GPL-2.0-only. Prior art links are references, not bundled code. Assess dependencies and their exact source notices before copying vendor SDK code or distributing combined binaries.
