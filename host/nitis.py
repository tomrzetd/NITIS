# SPDX-License-Identifier: GPL-2.0-only
"""NITIS N1 serial API. No automatic arm, retry, erase, or write-flash."""
import binascii
import json
import struct
import time
import threading
from pathlib import Path
from enum import IntEnum

MAX_PAYLOAD = 512
WIRE_CAP = 526
GPIO_PINS = frozenset([2, 3, *range(6, 16), 20, 21])

class Op(IntEnum):
    INFO=1; ARM=2; SAFE=3; STATUS=4; PING=5
    GPIO_MODE=16; GPIO_READ=17; SEQUENCE=18
    UART_OPEN=32; UART_CLOSE=33; UART_TX=34; UART_RX=35
    SPI_OPEN=48; SPI_CLOSE=49; SPI_ID=50; SPI_READ=51; SPI_SFDP=52
    BK_SPI_ENTER=64; BK_UART_LINK=65; JL_KEY=66

class NitisError(Exception):
    pass

def cobs_encode(data):
    out=bytearray([0]); pos=0; code=1
    for byte in data:
        if byte == 0:
            out[pos]=code; pos=len(out); out.append(0); code=1
        else:
            out.append(byte); code+=1
            if code==255:
                out[pos]=code; pos=len(out); out.append(0); code=1
    out[pos]=code
    return bytes(out)

def cobs_decode(data):
    out=bytearray(); i=0
    while i<len(data):
        code=data[i]; i+=1
        if not code or i+code-1>len(data):
            raise ValueError("invalid COBS")
        part=data[i:i+code-1]
        if 0 in part: raise ValueError("embedded delimiter")
        out.extend(part); i+=code-1
        if code!=255 and i<len(data): out.append(0)
    return bytes(out)

def pack(op,seq,payload=b""):
    if len(payload)>MAX_PAYLOAD: raise ValueError("payload too large")
    raw=struct.pack("<BBBHH",ord("N"),1,op,seq,len(payload))+payload
    return cobs_encode(raw+struct.pack("<H",binascii.crc_hqx(raw,0xffff)))+b"\0"

def unpack(wire):
    raw=cobs_decode(wire)
    if len(raw)<9: raise ValueError("short frame")
    magic,version,op,seq,n=struct.unpack_from("<BBBHH",raw)
    if magic!=ord("N") or version!=1 or n>MAX_PAYLOAD or len(raw)!=n+9:
        raise ValueError("invalid frame")
    if binascii.crc_hqx(raw[:-2],0xffff)!=struct.unpack_from("<H",raw,len(raw)-2)[0]:
        raise ValueError("CRC mismatch")
    return op,seq,raw[7:-2]

class Decoder:
    def __init__(self):
        self.buf=bytearray(); self.dropping=False
    def feed(self,data):
        for b in data:
            if b==0:
                frame=bytes(self.buf) if not self.dropping else b""
                self.buf.clear(); self.dropping=False
                if frame:
                    try: result=unpack(frame)
                    except ValueError: continue
                    yield result
            elif not self.dropping:
                if len(self.buf)>=WIRE_CAP:
                    self.buf.clear(); self.dropping=True
                else: self.buf.append(b)

def encode_sequence(steps):
    """Bounded device sequence; no arbitrary Python evaluation on the device."""
    if not isinstance(steps,list) or not 1<=len(steps)<=64:
        raise ValueError("1–64 sequence steps")
    data=bytearray(); total=0
    for step in steps:
        if not isinstance(step,dict): raise ValueError("step must be object")
        op=step.get("op")
        if op=="wait":
            ms=step.get("ms")
            if type(ms) is not int or not 0<=ms<=250: raise ValueError("wait 0–250 ms")
            total+=ms; data.extend(struct.pack("<BBH",1,0,ms))
        elif op in ("mode","sample"):
            pin=step.get("pin")
            if type(pin) is not int or pin not in GPIO_PINS: raise ValueError("pin not allowed")
            if op=="sample": data.extend(struct.pack("<BBH",2,pin,0))
            else:
                modes={"input":0,"low":1,"high":2}
                if step.get("mode") not in modes: raise ValueError("invalid GPIO mode")
                data.extend(struct.pack("<BBH",0,pin,modes[step["mode"]]))
        else: raise ValueError("invalid sequence op")
    if total>1000: raise ValueError("sequence duration exceeds 1000 ms")
    return bytes(data)

class Device:
    def __init__(self,port=None,*,transport=None,timeout=5.0):
        if transport is None:
            import serial
            transport=serial.Serial(port,115200,timeout=0.05,write_timeout=1)
        self.ser=transport; self.timeout=timeout;self.seq=0
        self.decoder=Decoder();self.lock=threading.RLock();self.failed=False
    def call(self,op,payload=b""):
        with self.lock:
            if self.failed: raise NitisError("session uncertain; close/reconnect")
            self.seq=(self.seq+1)&65535
            seq=self.seq; frame=pack(op,seq,payload)
            try:
                if self.ser.write(frame)!=len(frame): raise OSError("short serial write")
                deadline=time.monotonic()+self.timeout
                while time.monotonic()<deadline:
                    for rop,rseq,data in self.decoder.feed(self.ser.read(128)):
                        if rseq!=seq or rop!=(op|0x80):continue
                        if not data:raise OSError("empty response")
                        if data[0]:
                            raise NitisError("device status %d (%s)"%(data[0],{
                                1:"bad argument",2:"locked",3:"bad state",4:"unsupported",
                                5:"aborted",6:"I/O error"}.get(data[0],"unknown")))
                        return data[1:]
                raise TimeoutError("no matching N1 response; command not retried")
            except NitisError:
                raise
            except Exception:
                self.failed=True
                raise
    def info(self):return self.call(Op.INFO).decode("ascii")
    def status(self):
        a,u,s,lease,dropped=struct.unpack("<BBBII",self.call(Op.STATUS))
        return dict(armed=bool(a),uart=bool(u),spi=bool(s),lease_ms=lease,uart_dropped=dropped)
    def arm(self,*,confirmed_3v3=False):
        if confirmed_3v3 is not True: raise ValueError("measure target and explicitly confirm compatible 3.3 V I/O")
        self.call(Op.ARM,b"3V3")
    def safe(self):self.call(Op.SAFE)
    def ping(self):self.call(Op.PING)
    def gpio_mode(self,pin,mode):
        self.call(Op.GPIO_MODE,bytes([pin,{"input":0,"low":1,"high":2}[mode]]))
    def gpio_read(self,pin):return self.call(Op.GPIO_READ,bytes([pin]))[0]
    def sequence(self,steps):return list(self.call(Op.SEQUENCE,encode_sequence(steps)))
    def uart_open(self,baud=115200):self.call(Op.UART_OPEN,struct.pack("<I",baud))
    def uart_close(self):self.call(Op.UART_CLOSE)
    def uart_send(self,data):
        end=time.monotonic()+10
        pos=0
        while pos<len(data):
            if time.monotonic()>=end: raise TimeoutError("UART TX incomplete")
            n=struct.unpack("<H",self.call(Op.UART_TX,data[pos:pos+512]))[0]
            if n>min(512,len(data)-pos):raise NitisError("invalid TX count")
            pos+=n
            if not n:time.sleep(.005)
        return pos
    def uart_read(self,count=511):return self.call(Op.UART_RX,struct.pack("<H",count))
    def bk_uart_link(self,cen=False,timeout_ms=3500):
        self.call(Op.BK_UART_LINK,struct.pack("<BH",bool(cen),timeout_ms))
    def bk_spi_enter(self):
        result=self.call(Op.BK_SPI_ENTER)
        if len(result)!=3:raise NitisError("invalid Beken JEDEC response")
        return result
    def jl_key(self,timeout_ms=3000):
        result=self.call(Op.JL_KEY,struct.pack("<H",timeout_ms))
        if result not in (b"\0",b"\1"):raise NitisError("invalid JL key result")
        return result==b"\1"
    def spi_open(self,hz=1000000):self.call(Op.SPI_OPEN,struct.pack("<I",hz))
    def spi_close(self):self.call(Op.SPI_CLOSE)
    def spi_id(self):
        data=self.call(Op.SPI_ID)
        if len(data)!=3 or data in (b"\0"*3,b"\xff"*3):raise NitisError("no plausible JEDEC ID")
        return data
    def spi_read(self,addr,count,sfdp=False):
        if not 0<=addr<0x1000000 or not 1<=count<=480 or addr+count>0x1000000:
            raise ValueError("only bounded 24-bit read supported")
        data=self.call(Op.SPI_SFDP if sfdp else Op.SPI_READ,struct.pack("<IH",addr,count))
        if len(data)!=count:raise NitisError("short SPI read")
        return data
    def backup(self,dest,size,progress=None):
        """Explicit size; compare every chunk with a second complete pass.
        A failed backup remains .partial; existing destination never replaced."""
        import hashlib, os
        if not 1<=size<=0x1000000:raise ValueError("size 1..16 MiB, known from datasheet")
        dest=Path(dest); part=dest.with_name(dest.name+".partial")
        if dest.exists():raise FileExistsError(dest)
        ident=self.spi_id(); digest=hashlib.sha256()
        with part.open("xb") as f:
            for a in range(0,size,480):
                data=self.spi_read(a,min(480,size-a));f.write(data);digest.update(data)
                if progress:progress("read",a+len(data),size)
            f.flush();os.fsync(f.fileno())
        if self.spi_id()!=ident:raise NitisError("JEDEC changed")
        with part.open("rb") as f:
            for a in range(0,size,480):
                n=min(480,size-a)
                if self.spi_read(a,n)!=f.read(n):raise NitisError("verify mismatch at 0x%06x"%a)
                if progress:progress("verify",a+n,size)
        # Atomic no-clobber publication when filesystem supports hardlinks.
        # Fallback deliberately omitted: keep the verified .partial on FAT etc.
        os.link(part,dest);part.unlink()
        return {"jedec":ident.hex(),"size":size,"sha256":digest.hexdigest()}
    def close(self):
        try:
            if not self.failed:self.safe()
        except Exception:pass
        finally:self.ser.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()
