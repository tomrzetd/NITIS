# SPDX-License-Identifier: GPL-2.0-only
import hashlib
import io
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"host"))
from nitis import *

class Mock:
    def __init__(self):
        self.out=bytearray();self.calls=[];self.closed=False
    def write(self,b):
        op,seq,p=unpack(b[:-1]);self.calls.append((op,p))
        data=b""
        if op==Op.INFO:data=b"NITIS"
        if op==Op.UART_TX:data=struct.pack("<H",min(2,len(p)))
        if op==Op.SPI_ID:data=b"\xef\x40\x15"
        if op==Op.SPI_READ:
            a,n=struct.unpack("<IH",p);data=bytes((a+i)&255 for i in range(n))
        self.out.extend(pack(op|128,seq,b"\0"+data));return len(b)
    def read(self,n):
        n=min(n,7);b=bytes(self.out[:n]);del self.out[:n];return b
    def close(self):self.closed=True

class Tests(unittest.TestCase):
    def test_codec(self):
        r=random.Random(123)
        for n in range(513):
            data=r.randbytes(n);frame=pack(34,410,data)
            self.assertEqual(unpack(frame[:-1]),(34,410,data))
            self.assertEqual(list(Decoder().feed(frame)),[(34,410,data)])
            bad=bytearray(cobs_decode(frame[:-1]));bad[-1]^=1
            self.assertEqual(list(Decoder().feed(cobs_encode(bad)+b"\0")),[])
    def test_vector(self):
        # fixed cross-language vector with embedded zero and CRC
        self.assertEqual(pack(16,0x1234,b"\x02\x00").hex(),"074e01103412020202038aa600")
        self.assertEqual(binascii.crc_hqx(b"123456789",0xffff),0x29b1)
    def test_stream(self):
        d=Decoder();f=pack(1,2)
        self.assertEqual(list(d.feed(b"\x01"*700+b"\0"+f[:2])),[])
        self.assertEqual(list(d.feed(f[2:])),[(1,2,b"")])
    def test_api(self):
        m=Mock()
        with Device(transport=m) as d:
            self.assertEqual(d.info(),"NITIS")
            with self.assertRaises(ValueError):d.arm()
            self.assertNotIn(Op.ARM,[x[0] for x in m.calls])
            d.arm(confirmed_3v3=True);self.assertEqual(d.uart_send(b"abcde"),5)
        self.assertTrue(m.closed);self.assertEqual(m.calls[-1][0],Op.SAFE)
    def test_seq(self):
        self.assertEqual(encode_sequence([{"op":"mode","pin":2,"mode":"high"},{"op":"wait","ms":3}]),bytes([0,2,2,0,1,0,3,0]))
        for steps in ([{"op":"mode","pin":19,"mode":"high"}],[{"op":"wait","ms":251}],[{"op":"wait","ms":250}]*5):
            with self.assertRaises(ValueError):encode_sequence(steps)
    def test_backup(self):
        with tempfile.TemporaryDirectory() as td,Device(transport=Mock()) as d:
            p=Path(td)/"dump.bin";data=bytes(i&255 for i in range(1000))
            info=d.backup(p,1000)
            self.assertEqual(p.read_bytes(),data);self.assertEqual(info["sha256"],hashlib.sha256(data).hexdigest())
            with self.assertRaises(FileExistsError):d.backup(p,1000)
            reads=[x for x in d.ser.calls if x[0]==Op.SPI_READ];self.assertEqual(len(reads),6)
    def test_backup_mismatch(self):
        class Bad(Mock):
            count=0
            def write(self,b):
                op,seq,p=unpack(b[:-1])
                if op==Op.SPI_READ:
                    self.count+=1
                    if self.count==2:
                        self.out.extend(pack(op|128,seq,b"\0"+b"x"*20));return len(b)
                return super().write(b)
        with tempfile.TemporaryDirectory() as td,Device(transport=Bad()) as d:
            p=Path(td)/"dump.bin"
            with self.assertRaises(NitisError):d.backup(p,20)
            self.assertFalse(p.exists());self.assertTrue(p.with_name("dump.bin.partial").exists())
    def test_timeout_no_replay(self):
        class Silent(Mock):
            def write(self,b):self.calls.append(b);return len(b)
        m=Silent()
        with Device(transport=m,timeout=.001) as d:
            with self.assertRaises(TimeoutError):d.info()
            with self.assertRaises(NitisError):d.info()
        self.assertEqual(len(m.calls),1)
if __name__=="__main__":unittest.main()
