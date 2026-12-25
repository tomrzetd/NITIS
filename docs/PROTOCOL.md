# N1 protocol (revision 1)

USB CDC byte stream (host serial settings 115200, 8N1; USB is not a physical 115200-baud UART). No text banner. One outstanding command per client. No retransmission on timeout; a timeout may mean a command executed but its reply was lost. Close/reconnect and start in SAFE before continuing.

## Wire format

COBS-encode the following raw bytes and append a zero delimiter. All integers little-endian except the SPI wire address bytes generated internally by the device.

| Field | Size | Value |
|---|---:|---|
| Magic | 1 | 0x4E ('N') |
| Version | 1 | 1 |
| Opcode | 1 | Request 0x01–0x7f; response request OR 0x80 |
| Sequence ID | 2 | Host correlation ID |
| Length | 2 | 0–512 |
| Payload | length | Arguments or reply |
| CRC | 2 | CRC-16/CCITT-FALSE (poly 0x1021, init 0xffff, no reflect, xorout 0), over header+payload |

Raw size ≤521, wire buffer ≤526 bytes. Invalid COBS, version, length or CRC: silently discard. Overlong frames discarded until next delimiter. No auto-resend; CRC detects accidental corruption, not authentication. Only a physically connected, trusted host should use N1.

Test vector: GPIO_MODE sequence 0x1234 payload 02 00 → wire hex `074e01103412020202038aa600`.

All replies start with one status byte: 0 OK, 1 bad argument, 2 locked, 3 invalid state, 4 unsupported, 5 aborted, 6 I/O error. Any remaining bytes are a result; an error has no data.

| Hex op | Command | Request payload | OK result after status |
|---|---|---|---|
| 01 | INFO | empty | ASCII version/features |
| 02 | ARM | ASCII 3V3 | empty |
| 03 | SAFE | empty | empty |
| 04 | STATUS | empty | armed u8, UART u8, SPI u8, remaining lease ms u32, UART RX drop/error count u32 |
| 05 | PING | empty | empty |
| 10 | GPIO_MODE | GP u8, mode u8 (0 input, 1 low, 2 high) | empty |
| 11 | GPIO_READ | GP u8 | level u8 |
| 12 | SEQUENCE | 1–64 four-byte instructions (below) | one byte per sample, in order |
| 20 | UART_OPEN | baud u32, 1200–1000000 | empty |
| 21 | UART_CLOSE | empty | empty |
| 22 | UART_TX | 1–512 arbitrary bytes | number accepted into TX FIFO u16, possibly 0 |
| 23 | UART_RX | max count u16, 1–511 | bytes (possibly empty) |
| 30 | SPI_OPEN | clock u32, 100000–2000000 | empty |
| 31 | SPI_CLOSE | empty | empty |
| 32 | SPI_ID | empty | 3 bytes JEDEC |
| 33 | SPI_READ | address u32, length u16 | 1–480 bytes |
| 34 | SPI_SFDP | address u32, length u16 | 1–480 bytes |
| 40 | BK_SPI_ENTER | empty; confirmed GP20 CEN wiring | JEDEC (3 bytes); SPI open |
| 41 | BK_UART_LINK | CEN flag u8, timeout ms u16 (100–3500) | empty; UART open |
| 42 | JL_KEY | timeout ms u16 (100–3000) | candidate ACK u8; pins released, disarmed |

After SPI boot entry, SPI read exclusively 0x03, SFDP 0x5a, JEDEC 0x9f. 24-bit bounds; no capacity inference or address-mode switching. 8-bit SPI mode 0. SPI clock may be rounded by hardware dividers. No raw unrestricted SPI command in this version.

Sequence instruction layout: [operation u8, GPIO u8, argument u16]. Op 0 mode (0..2), op 1 wait (GPIO must be 0, argument ≤250 ms), op 2 sample (argument 0). Maximum cumulative waits 1000 ms, maximum 64 instructions. Entire instruction stream validated before a GPIO operation. Output levels persist until changed or SAFE. Reserved pins cannot be selected. No rollback of completed electrical transitions on errors; aborted execution releases pins.

## Safety session

Reset and USB disconnect/DTR loss (as reported by Arduino-Pico USB CDC) release pins. ARM starts/restarts a session only after host manually measures/acknowledges voltage. All recognized armed operations renew a five-second lease (including GPIO reads and UART polls); STATUS and INFO do not. No auto-arm. SAFE is always accepted without an armed session. Only fixed non-overlapping pin groups are managed. UART RX now uses interrupts and a 16 KiB ring, but overflow/error still invalidates captures. Generic GPIO/sequence is not hard real-time. Vendor entry operations first release existing modes. JL key runs on PIO; USB host handoff is external. For guaranteed isolation, use independent hardware OE/power gating; software lease does not protect against firmware crash, wiring errors or external pullups.
