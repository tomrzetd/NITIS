# SPDX-License-Identifier: GPL-2.0-only
"""Native Tk workbench, using the same N1 API as CLI. No flash writes."""
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from serial.tools import list_ports
from nitis import Device, GPIO_PINS

class Desktop(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("NITIS — Reincarnating Silicon");self.geometry("820x590")
        self.dev=None;self.jobs=queue.Queue();self.events=queue.Queue()
        self.busy=False;self.uart=False;self.armed=False;self.spi=False;self.cancel=threading.Event()
        self.buttons={};self.confirm=tk.BooleanVar()
        top=ttk.Frame(self,padding=10);top.pack(fill="x")
        ttk.Label(top,text="NITIS",font=("TkDefaultFont",20,"bold")).pack(side="left")
        self.port=ttk.Combobox(top,width=18);self.port.pack(side="left",padx=8)
        ttk.Button(top,text="Refresh",command=self.refresh).pack(side="left")
        self.btn(top,"Connect",self.connect);self.btn(top,"Disconnect",lambda:self.submit(self.close_device))
        self.state=tk.StringVar(value="Disconnected");ttk.Label(self,textvariable=self.state).pack(anchor="w",padx=10)
        safety=ttk.Frame(self,padding=10);safety.pack(fill="x")
        ttk.Checkbutton(safety,text="Measured compatible 3.3 V I/O; wiring verified",variable=self.confirm,command=self.controls).pack(side="left")
        self.btn(safety,"Arm",lambda:self.submit(lambda:self.dev.arm(confirmed_3v3=True)))
        self.btn(safety,"SAFE",self.safe)
        tabs=ttk.Notebook(self);tabs.pack(expand=True,fill="both",padx=10,pady=10)
        term=ttk.Frame(tabs,padding=8);tabs.add(term,text="UART terminal")
        bar=ttk.Frame(term);bar.pack(fill="x")
        self.baud=ttk.Combobox(bar,width=10,values=[9600,57600,115200,230400,460800]);self.baud.set(115200);self.baud.pack(side="left")
        self.btn(bar,"UART Open",self.open_uart);self.btn(bar,"UART Close",lambda:self.submit(self.dev.uart_close))
        ttk.Button(bar,text="Clear",command=lambda:self.log.delete("1.0","end")).pack(side="left")
        self.log=tk.Text(term,height=16,background="#12201b",foreground="#9cdfb8",wrap="char");self.log.pack(expand=True,fill="both",pady=8)
        send=ttk.Frame(term);send.pack(fill="x");self.line=ttk.Entry(send);self.line.pack(side="left",expand=True,fill="x")
        self.eol=ttk.Combobox(send,width=6,values=["CR","LF","CRLF","None","HEX"],state="readonly");self.eol.set("CR");self.eol.pack(side="left")
        self.btn(send,"Send",self.send)
        gpio=ttk.Frame(tabs,padding=10);tabs.add(gpio,text="GPIO / sequence")
        row=ttk.Frame(gpio);row.pack(fill="x")
        self.pin=ttk.Combobox(row,width=6,values=sorted(GPIO_PINS),state="readonly");self.pin.set("2");self.pin.pack(side="left")
        for label,mode in [("Input","input"),("LOW","low"),("HIGH","high")]:
            self.btn(row,label,lambda m=mode:self.set_mode(m))
        self.btn(row,"Read GPIO",self.read_pin)
        self.seq=tk.Text(gpio,height=14);self.seq.pack(fill="both",expand=True,pady=8)
        self.seq.insert("1.0",'[\n {"op":"mode","pin":2,"mode":"low"},\n {"op":"wait","ms":100},\n {"op":"mode","pin":2,"mode":"input"},\n {"op":"sample","pin":2}\n]')
        self.btn(gpio,"Run sequence",self.sequence)
        spi=ttk.Frame(tabs,padding=10);tabs.add(spi,text="SPI NOR")
        ttk.Label(spi,text="Read only, known 3.3 V NOR, 24-bit addresses <=16 MiB").pack(anchor="w")
        row=ttk.Frame(spi);row.pack(fill="x",pady=8)
        self.hz=ttk.Combobox(row,width=12,values=[100000,1000000,2000000]);self.hz.set(1000000);self.hz.pack(side="left")
        self.btn(row,"SPI Open",self.open_spi);self.btn(row,"SPI Close",lambda:self.submit(self.dev.spi_close))
        self.btn(row,"JEDEC",lambda:self.submit(lambda:self.dev.spi_id().hex(" ")))
        self.btn(row,"SFDP",lambda:self.submit(lambda:self.dev.spi_read(0,256,True).hex(" ")))
        row=ttk.Frame(spi);row.pack(fill="x")
        ttk.Label(row,text="Known size (bytes)").pack(side="left");self.size=ttk.Entry(row,width=12);self.size.insert(0,"0x200000");self.size.pack(side="left")
        self.btn(row,"Backup + verify",self.backup)
        self.output=tk.Text(self,height=5,wrap="word");self.output.pack(fill="x",padx=10,pady=(0,10))
        self.refresh();self.controls()
        threading.Thread(target=self.worker,daemon=True).start()
        self.after(40,self.pump);self.protocol("WM_DELETE_WINDOW",self.quit_gui)
    def btn(self,parent,label,fn):
        b=ttk.Button(parent,text=label,command=fn);b.pack(side="left",padx=3);self.buttons[label]=b
    def refresh(self):
        ports=[p.device for p in list_ports.comports()];self.port["values"]=ports
        if ports and not self.port.get():self.port.set(ports[0])
    def controls(self):
        connected=bool(self.dev) and not self.dev.failed;ready=connected and self.armed and not self.busy
        enabled={"Connect":not self.dev and not self.busy,"Disconnect":bool(self.dev) and not self.busy,
                 "Arm":connected and self.confirm.get() and not self.busy,"SAFE":bool(self.dev),
                 "UART Open":ready,"UART Close":ready and self.uart,"Send":ready and self.uart,
                 "Input":ready,"LOW":ready,"HIGH":ready,"Read GPIO":ready,"Run sequence":ready,
                 "SPI Open":ready,"SPI Close":ready and self.spi,"JEDEC":ready and self.spi,
                 "SFDP":ready and self.spi,"Backup + verify":ready and self.spi}
        for key,b in self.buttons.items():b.configure(state="normal" if enabled.get(key) else "disabled")
    def submit(self,fn):
        if self.busy:return
        self.busy=True;self.cancel.clear();self.controls();self.jobs.put(fn)
    def connect(self):
        port=self.port.get().strip()
        if not port:messagebox.showerror("Port","Select the NITIS USB port");return
        def work():
            d=Device(port)
            try:info=d.info()
            except Exception:d.close();raise
            self.dev=d;return info
        self.submit(work)
    def close_device(self):
        if self.dev:self.dev.close()
        self.dev=None;return "Disconnected"
    def safe(self):
        if self.busy:self.cancel.set()
        elif self.dev:self.submit(self.dev.safe)
    def number(self,widget):
        try:return int(widget.get(),0)
        except ValueError:messagebox.showerror("Number","Invalid number");return None
    def open_uart(self):
        baud=self.number(self.baud)
        if baud is not None:self.submit(lambda:self.dev.uart_open(baud))
    def open_spi(self):
        hz=self.number(self.hz)
        if hz is not None:self.submit(lambda:self.dev.spi_open(hz))
    def send(self):
        text=self.line.get();eol=self.eol.get()
        try:data=bytes.fromhex(text) if eol=="HEX" else text.encode()+{"CR":b"\r","LF":b"\n","CRLF":b"\r\n","None":b""}[eol]
        except ValueError:messagebox.showerror("HEX","Invalid hexadecimal");return
        if len(data)>512:messagebox.showerror("UART","Maximum 512 bytes per send");return
        self.submit(lambda:self.dev.uart_send(data));self.line.delete(0,"end")
    def set_mode(self,mode):
        pin=int(self.pin.get());self.submit(lambda:self.dev.gpio_mode(pin,mode))
    def read_pin(self):
        pin=int(self.pin.get());self.submit(lambda:f"GP{pin} = {self.dev.gpio_read(pin)}")
    def sequence(self):
        import json
        try:steps=json.loads(self.seq.get("1.0","end"))
        except ValueError:messagebox.showerror("JSON","Invalid sequence");return
        self.submit(lambda:self.dev.sequence(steps))
    def backup(self):
        size=self.number(self.size)
        if size is None:return
        path=filedialog.asksaveasfilename(defaultextension=".bin")
        if not path:return
        def work():
            def progress(phase,n,total):
                if self.cancel.is_set():raise RuntimeError("backup cancelled; .partial retained")
                if n==total or n//65536!=(n-480)//65536:self.events.put(("log",f"{phase} {n}/{total}"))
            try:
                if self.uart:self.dev.uart_close()
                return self.dev.backup(path,size,progress)
            finally:
                if self.dev and not self.dev.failed:self.dev.safe()
        self.submit(work)
    def worker(self):
        import time
        last=0
        while True:
            try:fn=self.jobs.get(timeout=.02)
            except queue.Empty:fn=None
            if fn:
                try:
                    result=fn()
                    if result is not None:self.events.put(("log",str(result)))
                except Exception as e:self.events.put(("log",str(e)))
                finally:
                    if self.cancel.is_set() and self.dev and not self.dev.failed:
                        try:self.dev.safe()
                        except Exception as e:self.events.put(("log",str(e)))
                    self.events.put(("done",None))
            if self.dev and not self.dev.failed:
                try:
                    if self.uart:
                        b=self.dev.uart_read()
                        if b:self.events.put(("rx",b))
                    if time.monotonic()-last>.4 or fn:
                        s=self.dev.status();last=time.monotonic()
                        if s["uart_dropped"] and s["uart"]:
                            self.dev.uart_close();s["uart"]=False;self.events.put(("log","UART RX overflow; capture incomplete"))
                        self.armed=s["armed"];self.uart=s["uart"];self.spi=s["spi"]
                        self.events.put(("status",s))
                except Exception as e:
                    self.uart=False;self.events.put(("log",str(e)))
            elif self.dev and self.dev.failed:self.armed=self.uart=self.spi=False
            else:self.armed=self.uart=self.spi=False
    def pump(self):
        try:
            for _ in range(150):
                kind,value=self.events.get_nowait()
                if kind=="rx":
                    self.log.insert("end",value.decode(errors="replace"));self.log.see("end")
                    lines=int(self.log.index("end-1c").split(".")[0])
                    if lines>2000:self.log.delete("1.0",f"{lines-1500}.0")
                elif kind=="done":self.busy=False
                elif kind=="status":self.state.set(f"USB connected · {'Armed' if value['armed'] else 'SAFE'} · lease {value['lease_ms']} ms")
                else:
                    self.output.insert("end",value+"\n");self.output.see("end")
                    if not self.dev:self.state.set("Disconnected")
        except queue.Empty:pass
        if self.dev and self.dev.failed:self.state.set("Session uncertain — disconnect/reconnect")
        self.controls();self.after(40,self.pump)
    def quit_gui(self):
        if self.busy:
            self.cancel.set();messagebox.showinfo("NITIS","Cancelling current operation. Close again once it finishes.");return
        if self.dev:
            self.submit(self.close_device);self.after(100,self.quit_when_closed)
        else:self.destroy()
    def quit_when_closed(self):
        if self.busy:self.after(100,self.quit_when_closed)
        else:self.destroy()
if __name__=="__main__":Desktop().mainloop()
