# SPDX-License-Identifier: GPL-2.0-only
import argparse
import json
import sys
import time
import threading
from pathlib import Path
from nitis import Device, NitisError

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
    p=argparse.ArgumentParser(description="NITIS v0.1 — USB N1 commander")
    p.add_argument("--port",required=True)
    p.add_argument("--confirm-3v3",action="store_true",help="I measured compatible target voltage and verified wiring")
    sub=p.add_subparsers(dest="cmd",required=True)
    sub.add_parser("info");sub.add_parser("status")
    s=sub.add_parser("sequence");s.add_argument("file",type=Path)
    s=sub.add_parser("uart");s.add_argument("--baud",type=int,default=115200);s.add_argument("--eol",choices=["cr","lf","crlf","none"],default="cr")
    s=sub.add_parser("spi-id");s.add_argument("--hz",type=int,default=1000000)
    s=sub.add_parser("sfdp");s.add_argument("--hz",type=int,default=1000000)
    s=sub.add_parser("backup");s.add_argument("file",type=Path);s.add_argument("--size",type=lambda s:int(s,0),required=True);s.add_argument("--hz",type=int,default=1000000)
    a=p.parse_args()
    if a.cmd not in ("info","status") and not a.confirm_3v3:p.error("explicit --confirm-3v3 required")
    try:
        with Device(a.port) as d:
            print(d.info(),file=sys.stderr)
            if a.cmd=="info":return 0
            if a.cmd=="status":print(d.status());return 0
            d.arm(confirmed_3v3=True)
            if a.cmd=="sequence":print(d.sequence(json.loads(a.file.read_text(encoding="utf-8"))))
            elif a.cmd=="uart":terminal(d,a.baud,{"cr":b"\r","lf":b"\n","crlf":b"\r\n","none":b""}[a.eol])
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
