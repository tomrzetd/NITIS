# SPDX-License-Identifier: GPL-2.0-only
"""Read-only vendor adapters. Transport ownership belongs to the caller.
No erase, unlock, programming or vendor binary downloads."""
import hashlib
import os
import re
import struct
import sys
import time
from pathlib import Path
from nitis import NitisError

def capacity(jedec):
    if len(jedec)!=3 or jedec[0] in (0,255) or not 16<=jedec[2]<=24:
        raise NitisError("unknown JEDEC capacity; abort")
    return 1<<jedec[2]

def verified_backup(read, identify, dest, size, block, progress=None):
    """Two independent reads, exclusive partial file, atomic no-clobber."""
    ident=identify()
    if not 0<size<=capacity(ident) or size%block:
        raise ValueError(f"size must be <= detected capacity, multiple of {block}")
    dest=Path(dest); part=dest.with_name(dest.name+".partial")
    if dest.exists():raise FileExistsError(dest)
    digest=hashlib.sha256()
    with part.open("xb") as f:
        for addr in range(0,size,block):
            data=read(addr)
            if len(data)!=block:raise NitisError("short read")
            f.write(data);digest.update(data)
            if progress:progress("read",addr+block,size)
        f.flush();os.fsync(f.fileno())
    if identify()!=ident:raise NitisError("JEDEC changed during backup")
    with part.open("rb") as f:
        for addr in range(0,size,block):
            data=read(addr)
            if len(data)!=block or data!=f.read(block):
                raise NitisError(f"verify failed at 0x{addr:08x}")
            if progress:progress("verify",addr+block,size)
    if identify()!=ident:raise NitisError("JEDEC changed during verify")
    os.link(part,dest);part.unlink()
    return dict(jedec=ident.hex(" "),size=size,sha256=digest.hexdigest())

class Beken:
    """BK serial download protocol, only MID and 4K read opcodes."""
    def __init__(self,dev):
        self.dev=dev;self.rx=bytearray()
    def _receive(self,cmd,length,accepted_lengths):
        end=time.monotonic()+5
        marker=b"\x04\x0e\xff\x01\xe0\xfc\xf4"
        while time.monotonic()<end:
            self.rx.extend(self.dev.uart_read())
            i=self.rx.find(marker)
            if i<0:self.rx[:]=self.rx[-6:]
            else:
                del self.rx[:i]
                if len(self.rx)>=10:
                    reported=int.from_bytes(self.rx[7:9],"little")
                    if self.rx[9]!=cmd or reported not in accepted_lengths:
                        raise NitisError("unexpected Beken response command/length")
                    if len(self.rx)>=9+length:
                        body=bytes(self.rx[9:9+length]);del self.rx[:9+length]
                        if body[1]!=0:raise NitisError(f"Beken status {body[1]:02x}")
                        if self.dev.status()["uart_dropped"]:raise NitisError("UART overflow/error")
                        return body[2:]
            if len(self.rx)>8192:raise NitisError("Beken receive limit")
            time.sleep(.001)
        raise TimeoutError(f"Beken timeout command 0x{cmd:02x}")
    def _exchange(self,cmd,args,n,lengths):
        payload=bytes([cmd])+args
        self.dev.uart_send(b"\x01\xe0\xfc\xff\xf4"+struct.pack("<H",len(payload))+payload)
        return self._receive(cmd,n,lengths)
    def identify(self):
        data=self._exchange(0x0e,b"\x9f\0\0\0",6,(5,6))
        ident=data[1:4];capacity(ident);return ident
    def read_sector(self,addr):
        if not 0<=addr<0x1000000 or addr%4096:raise ValueError("aligned 24-bit sector required")
        data=self._exchange(0x09,struct.pack("<I",addr),4102,(4102,))
        if data[:4]!=struct.pack("<I",addr):raise NitisError("Beken address mismatch")
        return data[4:]
    def backup(self,dest,size,progress=None):
        return verified_backup(self.read_sector,self.identify,dest,size,4096,progress)

def parse_wch_reply(data,command):
    if len(data)<4 or data[0]!=command or data[1] not in (0,0x82):
        raise NitisError("WCH ISP invalid command/status")
    n=int.from_bytes(data[2:4],"little")
    if len(data)!=4+n:raise NitisError("WCH ISP length mismatch")
    return data[4:]

def wch_identify():
    """Native USB ISP (PC to target, not Pico). Single explicit ISP-class device."""
    try:
        import usb.core, usb.util
        try:
            import libusb_package
            backend=libusb_package.get_libusb1_backend()
        except ImportError:backend=None
    except ImportError as e:raise NitisError("Install PyUSB and libusb-package") from e
    found=[d for d in usb.core.find(find_all=True,backend=backend)
           if d.idVendor in (0x4348,0x1a86) and d.idProduct==0x55e0]
    if len(found)!=1:raise NitisError(f"Expected one WCH ISP USB device; found {len(found)}")
    d=found[0]
    try:
        d.set_configuration()
        intf=d.get_active_configuration()[(0,0)]
        if not any(e.bEndpointAddress==0x02 for e in intf) or not any(e.bEndpointAddress==0x82 for e in intf):
            raise NitisError("WCH ISP endpoints missing")
        usb.util.claim_interface(d,0)
        cmd=b"\xa1\x12\x00\x00\x00MCU ISP & WCH.CN"
        if d.write(0x02,cmd,timeout=1500)!=len(cmd):raise NitisError("short USB write")
        data=parse_wch_reply(bytes(d.read(0x82,64,timeout=1500)),0xa1)
        if len(data)<2:raise NitisError("short WCH device ID")
        return dict(vid=f"{d.idVendor:04x}",pid=f"{d.idProduct:04x}",
                    family=f"{data[1]:02x}",chip_id=f"{data[0]:02x}",
                    chip="CH592 candidate" if data[:2]==b"\x22\x92" else "unclassified",
                    response=data.hex(" "))
    finally:usb.util.dispose_resources(d)

def parse_jl_inquiry(data):
    if len(data)<36:raise NitisError("short SCSI INQUIRY")
    vendor=data[8:16].decode("ascii","replace").strip(" \0")
    product=data[16:32].decode("ascii","replace").strip(" \0")
    if not re.fullmatch(r"BR[0-9A-Z]{2,6}",vendor) or product not in ("UBOOT1.00","UBOOT2.00"):
        raise NitisError(f"Not a recognized JieLi boot device: {vendor!r} {product!r}")
    return dict(vendor=vendor,product=product,revision=data[32:36].decode("ascii","replace").strip(),
                note="Boot device found; use matching licensed RAM loader before flash read" if product=="UBOOT1.00" else "ROM detected; flash commands not enabled until variant validation")

def jl_inquiry(path):
    """Standard SCSI INQUIRY only; no raw vendor command to any disk."""
    if sys.platform!="win32":raise NitisError("Native JL INQUIRY currently Windows only")
    if not re.fullmatch(r"\\\\\.\\(?:[A-Za-z]:|PhysicalDrive[0-9]+)",path):
        raise ValueError(r"Explicit device path required, e.g. \\.\E:")
    import ctypes as C
    from ctypes import wintypes as W
    class SPT(C.Structure):
        _fields_=[("Length",W.USHORT),("ScsiStatus",C.c_ubyte),("PathId",C.c_ubyte),
                  ("TargetId",C.c_ubyte),("Lun",C.c_ubyte),("CdbLength",C.c_ubyte),
                  ("SenseInfoLength",C.c_ubyte),("DataIn",C.c_ubyte),
                  ("DataTransferLength",W.ULONG),("TimeOutValue",W.ULONG),
                  ("DataBufferOffset",C.c_size_t),("SenseInfoOffset",W.ULONG),
                  ("Cdb",C.c_ubyte*16)]
    class Packet(C.Structure):
        _fields_=[("spt",SPT),("sense",C.c_ubyte*32),("data",C.c_ubyte*36)]
    k=C.WinDLL("kernel32",use_last_error=True)
    k.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,W.LPVOID,W.DWORD,W.DWORD,W.HANDLE]
    k.CreateFileW.restype=W.HANDLE
    k.DeviceIoControl.argtypes=[W.HANDLE,W.DWORD,W.LPVOID,W.DWORD,W.LPVOID,W.DWORD,C.POINTER(W.DWORD),W.LPVOID]
    k.DeviceIoControl.restype=W.BOOL;k.CloseHandle.argtypes=[W.HANDLE]
    h=k.CreateFileW(path,0xc0000000,3,None,3,0,None)
    if h==C.c_void_p(-1).value:raise C.WinError(C.get_last_error())
    try:
        p=Packet();p.spt.Length=C.sizeof(SPT);p.spt.CdbLength=6;p.spt.SenseInfoLength=32
        p.spt.DataIn=1;p.spt.DataTransferLength=36;p.spt.TimeOutValue=3
        p.spt.DataBufferOffset=Packet.data.offset;p.spt.SenseInfoOffset=Packet.sense.offset
        p.spt.Cdb[:6]=(0x12,0,0,0,36,0);got=W.DWORD()
        if not k.DeviceIoControl(h,0x4d004,C.byref(p),C.sizeof(p),C.byref(p),C.sizeof(p),C.byref(got),None):
            raise C.WinError(C.get_last_error())
        if p.spt.ScsiStatus or p.spt.DataTransferLength<36:raise NitisError("SCSI INQUIRY failed")
        return parse_jl_inquiry(bytes(p.data))
    finally:k.CloseHandle(h)
