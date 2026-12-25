# SPDX-License-Identifier: GPL-2.0-only
import argparse
import json
import sys
import time
import threading
from pathlib import Path
from nitis import Device, NitisError
from vendor import Beken, capacity, wch_identify, jl_inquiry

def terminal(dev,baud,ending):
    """Line-send and continuous binary receive; Ctrl+C returns to safe mode."""
    dev.uart_open(baud)
    stop=threading.Event(); failure=[]
    def rx():
        try:
            while not stop.is_set():
                data=dev.uart_read()
                if data:sys.stdout.buffer.write(data);sys.stdout.buffer.flush()
                if dev.status()["uart_dropped"]:raise NitisError("UART RX overflow; capture incomplete")
                stop.wait(.01)
        except Exception as e:
            failure.append(e);stop.set();print("\nRX stopped:",e,file=sys.stderr)
    t=threading.Thread(target=rx,daemon=True);t.start()
    print("Terminal (line input, Ctrl+C or EOF exits).",file=sys.stderr)
    try:
        for line in sys.stdin:
            if stop.is_set():break
            dev.uart_send(line.rstrip("\r\n").encode()+ending)
    except KeyboardInterrupt:pass
    finally:
        stop.set();t.join(3)
        if not t.is_alive() and not dev.failed:dev.uart_close()
    if failure:raise failure[0]

def main():
    p=argparse.ArgumentParser(description="NITIS v0.3 — USB N1 commander")
    p.add_argument("--port")
    p.add_argument("--confirm-3v3",action="store_true",help="I measured compatible target voltage and verified wiring")
    sub=p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("info");sub.add_parser("status")
    s=sub.add_parser("sequence");s.add_argument("file",type=Path)
    s=sub.add_parser("uart");s.add_argument("--baud",type=int,default=115200);s.add_argument("--eol",choices=["cr","lf","crlf","none"],default="cr")
    s=sub.add_parser("spi-id");s.add_argument("--hz",type=int,default=1000000)
    s=sub.add_parser("sfdp");s.add_argument("--hz",type=int,default=1000000)
    s=sub.add_parser("backup");s.add_argument("file",type=Path);s.add_argument("--size",type=lambda s:int(s,0),required=True);s.add_argument("--hz",type=int,default=1000000)
    for name in ("bk-id","bk-backup"):
        v=sub.add_parser(name);v.add_argument("--cen",action="store_true",help="verified protected CEN on GP20")
        if name=="bk-backup":v.add_argument("file",type=Path);v.add_argument("--size",type=lambda x:int(x,0),required=True)
    v=sub.add_parser("bk-spi-backup");v.add_argument("file",type=Path);v.add_argument("--size",type=lambda x:int(x,0),required=True)
    sub.add_parser("bk-spi-id")
    v=sub.add_parser("jl-key");v.add_argument("--ms",type=int,default=3000)
    sub.add_parser("wch-id")
    v=sub.add_parser("jl-inquiry");v.add_argument("device")
    a=p.parse_args()
    if a.cmd in ("wch-id","jl-inquiry"):
        try:print(json.dumps(wch_identify() if a.cmd=="wch-id" else jl_inquiry(a.device),indent=2));return 0
        except Exception as e:print("NITIS:",e,file=sys.stderr);return 1
    if not a.port:p.error("--port required for Pico commands")
    if a.cmd not in ("info","status") and not a.confirm_3v3:p.error("explicit --confirm-3v3 required")
    try:
        with Device(a.port) as d:
            print(d.info(),file=sys.stderr)
            if a.cmd=="info":return 0
            if a.cmd=="status":print(d.status());return 0
            d.arm(confirmed_3v3=True)
            if a.cmd=="sequence":print(d.sequence(json.loads(a.file.read_text(encoding="utf-8"))))
            elif a.cmd=="uart":terminal(d,a.baud,{"cr":b"\r","lf":b"\n","crlf":b"\r\n","none":b""}[a.eol])
            elif a.cmd in ("bk-id","bk-backup","bk-spi-id","bk-spi-backup"):
                def progress(phase,n,total):
                    if n==total or n//65536!=(n-4096)//65536:print(f"{phase}: {n}/{total}",file=sys.stderr)
                if a.cmd.startswith("bk-spi"):
                    ident=d.bk_spi_enter();reader=d
                else:
                    print("Power-cycle target now unless using verified CEN.",file=sys.stderr,flush=True)
                    d.bk_uart_link(a.cen);reader=Beken(d);ident=reader.identify()
                cap=capacity(ident);print(f"JEDEC {ident.hex(' ')}; {cap} bytes",file=sys.stderr)
                if a.cmd.endswith("backup"):
                    if not 0<a.size<=cap:raise ValueError("size exceeds detected capacity")
                    print(json.dumps(reader.backup(a.file,a.size,progress),indent=2))
            elif a.cmd=="jl-key":
                print("Candidate ACK; hand off to PC USB for INQUIRY" if d.jl_key(a.ms) else "No ACK")
            else:
                d.spi_open(a.hz)
                if a.cmd=="spi-id":print(d.spi_id().hex(" "))
                elif a.cmd=="sfdp":print(d.spi_read(0,256,sfdp=True).hex(" "))
                else:
                    def progress(phase,n,total):
                        if n==total or n//65536!=(n-480)//65536: print(f"{phase}: {n}/{total}",file=sys.stderr)
                    print(json.dumps(d.backup(a.file,a.size,progress),indent=2))
                d.spi_close()
        return 0
    except (NitisError,OSError,ValueError) as e:
        print("NITIS:",e,file=sys.stderr);return 1
if __name__=="__main__":sys.exit(main())
