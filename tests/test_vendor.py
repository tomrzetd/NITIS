# SPDX-License-Identifier: GPL-2.0-only
import sys, tempfile, unittest, struct
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"host"))
from vendor import Beken, capacity, verified_backup, parse_wch_reply, parse_jl_inquiry, NitisError

class FakeUART:
    def __init__(self):self.out=bytearray();self.calls=[];self.bad=False
    def uart_send(self,data):
        self.calls.append(data);cmd=data[7]
        if cmd==14:
            body=b"\x0e\0\0\xef\x40\x15";length=5 # historical ROM reports 5 instead of 6
        elif cmd==9:
            addr=data[8:12];body=bytes([9,0])+ (b"\x01\0\0\0" if self.bad else addr)+bytes(range(256))*16;length=len(body)
        else:raise AssertionError("unexpected command")
        self.out.extend(b"noise\x04\x0e\xff\x01\xe0\xfc\xf4"+struct.pack("<H",length)+body)
        return len(data)
    def uart_read(self):
        b=bytes(self.out[:511]);del self.out[:511];return b
    def status(self):return {"uart_dropped":0}

class TestVendor(unittest.TestCase):
    def test_beken_wire(self):
        d=FakeUART();b=Beken(d)
        self.assertEqual(b.identify(),b"\xef\x40\x15")
        self.assertEqual(d.calls[0].hex(),"01e0fcfff405000e9f000000")
        self.assertEqual(len(b.read_sector(0x1000)),4096)
        self.assertEqual(d.calls[1].hex(),"01e0fcfff405000900100000")
        d.bad=True
        with self.assertRaises(NitisError):b.read_sector(0x1000)
    def test_backup(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"a.bin";b=Beken(FakeUART())
            self.assertEqual(b.backup(p,8192)["size"],8192)
            self.assertEqual(p.read_bytes(),bytes(range(256))*32)
            with self.assertRaises(FileExistsError):b.backup(p,8192)
            with self.assertRaises(ValueError):b.backup(Path(td)/"b.bin",0x300000)
            self.assertEqual(capacity(b.identify()),0x200000)
    def test_verify_mismatch(self):
        calls=[0]
        def read(a):
            calls[0]+=1;return bytes([calls[0]])*4096
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"a.bin"
            with self.assertRaises(NitisError):
                verified_backup(read,lambda:b"\xef\x40\x15",p,4096,4096)
            self.assertFalse(p.exists());self.assertTrue(Path(str(p)+".partial").exists())
    def test_wch(self):
        self.assertEqual(parse_wch_reply(bytes.fromhex("a10002002292"),0xa1),b"\x22\x92")
        for raw in ("a10102002292","a10003002292","a20002002292"):
            with self.assertRaises(NitisError):parse_wch_reply(bytes.fromhex(raw),0xa1)
    def test_jl(self):
        data=bytes(8)+b"BR25    "+b"UBOOT1.00       "+b"1.00"
        self.assertEqual(parse_jl_inquiry(data)["product"],"UBOOT1.00")
        with self.assertRaises(NitisError):parse_jl_inquiry(data.replace(b"BR25",b"DISK"))
