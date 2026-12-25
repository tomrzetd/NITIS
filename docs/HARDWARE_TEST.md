# Bench acceptance checklist — not yet performed

Use only a personally owned or authorized, isolated target. All tests initially run without target power or attached signals.

| Test | Expected result | Observed |
|---|---|---|
| Arduino-Pico 6.5.0 compile and UF2 upload | Successful build, USB CDC enumerates | Pending |
| CLI info/status, no target | NITIS version; armed false | Pending |
| Invalid request/CRC | No GPIO operation | Host test only |
| GP2 LED sequence with resistor | Two pulses and input | Pending |
| GP2 DC high then lease expired | ~3.3 V driven, then input (use 10 kΩ pulldown for measurement) | Pending |
| Disconnect USB host with target independently powered | External hardware safe; no back-power | Pending, requires protected harness |
| UART loopback (GP0→GP1 only) | API TX = RX, includes 0x00/0xFF | Pending |
| F660 UART | boot console output; enter commands manually | Pending NITIS hardware |
| Standalone known NOR at 100 kHz | Repeat JEDEC, valid SFDP signature if supported | Pending |
| NOR two-pass backup | exact capacity, equality and SHA-256 | Pending |
| GPIO boot sequence on BK/JL/WCH | target-specific verification required | Not implemented as vendor driver |

Log board revision, Arduino core version, target chip/full marking, measured Vref, wiring, baud/clock, observed output, and failure details. No erase/write testing with this release. Keep firmware dumps out of public repository.

## UART loopback script

With only GP0 to GP1 jumper on Pico and no other target connected:

```python
# run from repo root
import sys,time
sys.path.insert(0,"host")
from nitis import Device
with Device("COM8") as d:
    d.arm(confirmed_3v3=True)
    d.uart_open(115200)
    src=bytes(range(256))
    d.uart_send(src)
    got=bytearray()
    end=time.monotonic()+2
    while len(got)<len(src) and time.monotonic()<end:
        got.extend(d.uart_read())
    print("match:",bytes(got)==src,"received:",len(got),d.status())
    assert bytes(got)==src and not d.status()["uart_dropped"]
```
