# SPDX-License-Identifier: GPL-2.0-only
"""Native Tk workbench, using the same N1 API as CLI. No flash writes."""
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from serial.tools import list_ports
from nitis import Device, GPIO_PINS, NitisError
from vendor import Beken, capacity, jl_inquiry, wch_identify
import time
import codecs

class Desktop(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("NITIS v0.3 — Reincarnating Silicon");self.geometry("975x730");self.minsize(800,620)
        self.configure(bg="#091510")
        style=ttk.Style(self);style.theme_use("clam")
        style.configure(".",background="#10231b",foreground="#b5e7c7",fieldbackground="#08120e",font=("Segoe UI",10))
        style.configure("TButton",background="#183a2a",foreground="#b9fbd1",bordercolor="#2b5942",padding=6)
        style.map("TButton",background=[("active","#235d3e"),("disabled","#18241e")],foreground=[("disabled","#61786b")])
        style.configure("TEntry",fieldbackground="#08120e",foreground="#d2fce0",insertcolor="#6dff9c")
        style.configure("TCombobox",fieldbackground="#08120e",foreground="#c7f4d6",arrowcolor="#8cffb4")
        style.map("TCombobox",fieldbackground=[("readonly","#08120e")],foreground=[("readonly","#c7f4d6")])
        style.configure("TNotebook",background="#091510",borderwidth=0)
        style.configure("TNotebook.Tab",padding=(12,8),background="#142b20")
        style.map("TNotebook.Tab",background=[("selected","#205739")],foreground=[("selected","#e0ffe8")])
        self.dev=None;self.jobs=queue.Queue();self.events=queue.Queue()
        self.busy=False;self.uart=False;self.armed=False;self.spi=False;self.cancel=threading.Event()
        self.buttons={};self.confirm=tk.BooleanVar()
        self.vendor=None;self.ident=None;self.rx_count=0;self.tx_count=0;self.history=[];self.histpos=0
        self.timestamps=tk.BooleanVar();self.autoscroll=tk.BooleanVar(value=True);self.hexrx=tk.BooleanVar();self.hexrx.trace_add("write",lambda *_:self.decoder.reset())
        self.decoder=codecs.getincrementaldecoder("utf-8")("replace")
        self.counter=tk.StringVar(value="RX 0 B  ·  TX 0 B")
        self.capture=bytearray()
        top=ttk.Frame(self,padding=10);top.pack(fill="x")
        ttk.Label(top,text="NITIS",font=("TkDefaultFont",20,"bold")).pack(side="left")
        self.port=ttk.Combobox(top,width=18);self.port.pack(side="left",padx=8)
        ttk.Button(top,text="Refresh",command=self.refresh).pack(side="left")
        self.btn(top,"Connect",self.connect);self.btn(top,"Disconnect",lambda:self.submit(self.close_device))
        self.state=tk.StringVar(value="Disconnected");ttk.Label(self,textvariable=self.state).pack(anchor="w",padx=10)
        safety=ttk.Frame(self,padding=10);safety.pack(fill="x")
        ttk.Checkbutton(safety,text="Measured compatible 3.3 V I/O; wiring verified",variable=self.confirm,command=self.confirm_changed).pack(side="left")
        self.btn(safety,"Arm",lambda:self.submit(self.arm_work))
        self.btn(safety,"SAFE",self.safe)
        tabs=ttk.Notebook(self);tabs.pack(expand=True,fill="both",padx=10,pady=10)
        term=ttk.Frame(tabs,padding=8);tabs.add(term,text=">_  UART terminal")
        header=tk.Frame(term,bg="#10281c");header.pack(fill="x")
        tk.Label(header,text="●  ●  ●",fg="#60dc8b",bg="#10281c",font=("Consolas",11)).pack(side="left",padx=8,pady=5)
        tk.Label(header,text="nitis@target: ~$   /   UART console",fg="#7ab895",bg="#10281c",font=("Consolas",11)).pack(side="left",padx=16)
        bar=ttk.Frame(term);bar.pack(fill="x",pady=(5,2))
        self.baud=ttk.Combobox(bar,width=9,values=[9600,57600,115200,230400,460800,921600]);self.baud.set(115200);self.baud.pack(side="left")
        self.btn(bar,"UART Open",self.open_uart);self.btn(bar,"UART Close",lambda:self.submit(self.dev.uart_close))
        for label,var in [("Time",self.timestamps),("Scroll",self.autoscroll),("HEX RX",self.hexrx)]:
            ttk.Checkbutton(bar,text=label,variable=var).pack(side="left",padx=5)
        bar2=ttk.Frame(term);bar2.pack(fill="x")
        ttk.Button(bar2,text="Clear  Ctrl+L",command=self.clear_terminal).pack(side="left")
        ttk.Button(bar2,text="Copy",command=self.copy_terminal).pack(side="left",padx=4)
        ttk.Button(bar2,text="Save RX (last 16 MiB)",command=self.save_capture).pack(side="left")
        self.filter=ttk.Entry(bar2,width=18);self.filter.pack(side="left",padx=6)
        ttk.Button(bar2,text="Find",command=self.find_terminal).pack(side="left")
        logbox=ttk.Frame(term);logbox.pack(expand=True,fill="both",pady=6)
        scroll=ttk.Scrollbar(logbox);scroll.pack(side="right",fill="y")
        self.log=tk.Text(logbox,height=16,background="#050d09",foreground="#96f7ae",insertbackground="#90ffa8",
                         font=("Consolas",11),wrap="char",borderwidth=0,highlightthickness=1,highlightbackground="#294f39",
                         padx=12,pady=10,yscrollcommand=scroll.set,state="disabled")
        self.log.pack(expand=True,fill="both");scroll.configure(command=self.log.yview)
        self.log.tag_configure("time",foreground="#629a7c");self.log.tag_configure("hex",foreground="#f0cf7a")
        self.log.tag_configure("find",background="#466c34",foreground="#fff")
        send=ttk.Frame(term);send.pack(fill="x")
        ttk.Label(send,text="❯",foreground="#67ff9c",font=("Consolas",15,"bold")).pack(side="left")
        self.line=ttk.Entry(send,font=("Consolas",11));self.line.pack(side="left",expand=True,fill="x",padx=5)
        self.eol=ttk.Combobox(send,width=6,values=["CR","LF","CRLF","None","HEX"],state="readonly");self.eol.set("CR");self.eol.pack(side="left")
        self.btn(send,"Send",self.send)
        self.line.bind("<Return>",lambda e:self.send());self.line.bind("<Up>",lambda e:self.recall(-1));self.line.bind("<Down>",lambda e:self.recall(1))
        self.bind("<Control-l>",lambda e:self.clear_terminal())
        ttk.Label(term,textvariable=self.counter,font=("Consolas",10)).pack(anchor="w",pady=4)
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
        vendor=ttk.Frame(tabs,padding=12);tabs.add(vendor,text="Vendor engines")
        ttk.Label(vendor,text="BEKEN  /  WCH  /  JIELI",font=("Consolas",16,"bold")).pack(anchor="w")
        ttk.Label(vendor,text="Read-only bench preview · verify voltage / wiring first · no erase or program").pack(anchor="w",pady=5)
        row=ttk.Frame(vendor);row.pack(fill="x",pady=6)
        self.profile=ttk.Combobox(row,state="readonly",width=30,values=["BK7252 / BK7238 UART","BK7252 SPI boot mode","JieLi USB_KEY"]);self.profile.current(0);self.profile.pack(side="left")
        self.cen=tk.BooleanVar();ttk.Checkbutton(row,text="CEN via protected GP20",variable=self.cen).pack(side="left",padx=5)
        self.btn(row,"Enter + identify",self.vendor_enter)
        self.vguide=tk.StringVar();ttk.Label(vendor,textvariable=self.vguide,wraplength=840,justify="left").pack(anchor="w",pady=6)
        self.profile.bind("<<ComboboxSelected>>",lambda e:self.vendor_guide());self.vendor_guide()
        row=ttk.Frame(vendor);row.pack(fill="x",pady=6)
        ttk.Label(row,text="Backup bytes").pack(side="left")
        self.vsize=ttk.Entry(row,width=14);self.vsize.insert(0,"0x200000");self.vsize.pack(side="left",padx=6)
        self.btn(row,"Vendor backup + verify",self.vendor_backup)
        ttk.Separator(vendor).pack(fill="x",pady=12)
        ttk.Label(vendor,text="PC USB (separate from NITIS Pico)",font=("Consolas",12,"bold")).pack(anchor="w")
        row=ttk.Frame(vendor);row.pack(fill="x",pady=5)
        self.btn(row,"WCH USB identify",lambda:self.submit(wch_identify))
        ttk.Label(row,text="CH592 ISP USB VID/PID only; no auto erase").pack(side="left",padx=8)
        row=ttk.Frame(vendor);row.pack(fill="x",pady=6)
        ttk.Label(row,text="JL USB path (Windows)").pack(side="left")
        self.jlpath=ttk.Entry(row,width=22);self.jlpath.insert(0,r"\\.\E:");self.jlpath.pack(side="left",padx=5)
        self.btn(row,"JL INQUIRY",self.jl_probe)
        ttk.Label(vendor,text="JL USB_KEY ACK is only a candidate. Disconnect the key interface and hand off to PC USB before INQUIRY. UBOOT1 requires a chip-matched RAM loader, not included.",wraplength=830).pack(anchor="w",pady=8)
        self.output=tk.Text(self,height=5,wrap="word",background="#07120c",foreground="#9bd0ad",font=("Consolas",10),borderwidth=0)
        self.output.pack(fill="x",padx=10,pady=(0,10))
        self.refresh();self.controls()
        threading.Thread(target=self.worker,daemon=True).start()
        self.after(40,self.pump);self.protocol("WM_DELETE_WINDOW",self.quit_gui)
    def btn(self,parent,label,fn):
        b=ttk.Button(parent,text=label,command=fn);b.pack(side="left",padx=3);self.buttons[label]=b
    def refresh(self):
        ports=[p.device for p in list_ports.comports()];self.port["values"]=ports
        if ports and not self.port.get():self.port.set(ports[0])
    def controls(self):
        connected=bool(self.dev) and not self.dev.failed;ready=connected and self.armed and not self.busy and self.confirm.get();normal=ready and not self.vendor
        enabled={"Connect":not self.dev and not self.busy,"Disconnect":bool(self.dev) and not self.busy,
                 "Arm":connected and self.confirm.get() and not self.busy,"SAFE":bool(self.dev),
                 "UART Open":normal,"UART Close":normal and self.uart,"Send":normal and self.uart,
                 "Input":normal,"LOW":normal,"HIGH":normal,"Read GPIO":normal,"Run sequence":normal,
                 "SPI Open":normal,"SPI Close":normal and self.spi,"JEDEC":normal and self.spi,
                 "SFDP":normal and self.spi,"Backup + verify":normal and self.spi,
                 "Enter + identify":ready and not self.vendor,"Vendor backup + verify":ready and self.vendor in ("bk-uart","bk-spi"),
                 "WCH USB identify":not self.busy and not self.vendor,"JL INQUIRY":not self.busy and not self.vendor}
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
        self.dev=None;self.vendor=None;self.ident=None;return "Disconnected"
    def confirm_changed(self):
        if not self.confirm.get() and self.armed:self.safe()
        self.controls()
    def safe(self):
        if self.busy:self.cancel.set()
        elif self.dev:self.submit(self.safe_work)
    def arm_work(self):
        self.dev.arm(confirmed_3v3=True);self.vendor=None;self.ident=None;self.uart=self.spi=False
    def safe_work(self):
        try:self.dev.safe()
        finally:self.vendor=None;self.ident=None;self.uart=self.spi=self.armed=False
    def clear_terminal(self):
        self.log.configure(state="normal");self.log.delete("1.0","end");self.log.configure(state="disabled")
        self.capture.clear();self.rx_count=self.tx_count=0;self.decoder.reset();self.update_counter()
    def update_counter(self):
        self.counter.set(f"RX {self.rx_count:,} B  ·  TX {self.tx_count:,} B  ·  {'UART open' if self.uart else 'UART closed'}")
    def copy_terminal(self):
        try:data=self.log.get("sel.first","sel.last")
        except tk.TclError:data=self.log.get("1.0","end-1c")
        self.clipboard_clear();self.clipboard_append(data)
    def save_capture(self):
        p=filedialog.asksaveasfilename(defaultextension=".bin")
        if p:
            try:
                with open(p,"wb") as f:f.write(self.capture)
            except OSError as e:messagebox.showerror("Save",str(e))
    def find_terminal(self):
        self.log.tag_remove("find","1.0","end");needle=self.filter.get()
        if not needle:return
        start="1.0";first=None
        while True:
            pos=self.log.search(needle,start,stopindex="end",nocase=True)
            if not pos:break
            end=f"{pos}+{len(needle)}c";self.log.tag_add("find",pos,end);start=end
            if first is None:first=pos
        if first:self.log.see(first)
    def recall(self,step):
        self.histpos=max(0,min(len(self.history),self.histpos+step))
        self.line.delete(0,"end")
        if self.histpos<len(self.history):self.line.insert(0,self.history[self.histpos])
        return "break"
    def vendor_guide(self):
        i=self.profile.current()
        self.vguide.set(["GP0 TX → target UART2 RX; GP1 RX ← target TX; GND common. Use manual target power cycle during link, or verified open-drain CEN on GP20.",
          "GP16 MISO, GP17 CS#, GP18 CLK, GP19 MOSI; GP20 CEN open drain. Confirm BK7252 TDO/TMS/TCK/TDI and external pull-up before selecting.",
          "GP8 D+ clock / GP9 D− data, open-drain interface and verified pull-ups. Isolate PC USB data during key generation. No automatic USB host switch."][i])
    def vendor_enter(self):
        mode=self.profile.current();cen=self.cen.get()
        if mode==1 and not cen:messagebox.showerror("CEN","SPI entry requires confirmed protected CEN on GP20");return
        if not messagebox.askokcancel("Verify target","Confirm target pinout, voltage, isolation and separate power. For UART without CEN, power-cycle target immediately after OK. For JL verify isolated USB data lines and external open-drain interface."):return
        def work():
            try:
                if mode==0:
                    self.dev.bk_uart_link(cen);self.vendor="bk-uart"
                    self.ident=Beken(self.dev).identify()
                elif mode==1:
                    self.ident=self.dev.bk_spi_enter();self.vendor="bk-spi"
                    capacity(self.ident)
                else:
                    ack=self.dev.jl_key()
                    return "JL key: candidate ACK; connect target to PC USB and use JL INQUIRY" if ack else "JL key: no ACK; inspect wiring, variant, and power cycle"
                return f"Beken link OK · JEDEC {self.ident.hex(' ')} · {capacity(self.ident):,} B"
            except Exception:
                if not self.dev.failed:self.safe_work()
                raise
        self.submit(work)
    def vendor_backup(self):
        if not self.ident:return
        size=self.number(self.vsize)
        if size is None:return
        if not 0<size<=capacity(self.ident):messagebox.showerror("Size","Exceeds detected capacity");return
        dest=filedialog.asksaveasfilename(defaultextension=".bin")
        if not dest:return
        mode=self.vendor
        def work():
            def progress(phase,n,total):
                if self.cancel.is_set():raise NitisError("cancelled; partial retained")
                if n==total or n//65536!=(n-4096)//65536:self.events.put(("log",f"{phase} {n:,}/{total:,}"))
            try:
                if mode=="bk-uart":return Beken(self.dev).backup(dest,size,progress)
                return self.dev.backup(dest,size,progress)
            finally:
                if not self.dev.failed:self.safe_work()
        self.submit(work)
    def jl_probe(self):
        path=self.jlpath.get().strip()
        self.submit(lambda:jl_inquiry(path))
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
        if self.busy or not self.armed or not self.uart or self.vendor:return
        text=self.line.get();eol=self.eol.get()
        try:data=bytes.fromhex(text) if eol=="HEX" else text.encode()+{"CR":b"\r","LF":b"\n","CRLF":b"\r\n","None":b""}[eol]
        except ValueError:messagebox.showerror("HEX","Invalid hexadecimal");return
        if len(data)>512:messagebox.showerror("UART","Maximum 512 bytes per send");return
        if not data:return
        if text:self.history.append(text);self.history=self.history[-100:]
        self.histpos=len(self.history)
        def work():
            n=self.dev.uart_send(data);self.events.put(("tx",n))
        self.submit(work);self.line.delete(0,"end")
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
                        try:self.safe_work()
                        except Exception as e:self.events.put(("log",str(e)))
            if self.dev and not self.dev.failed:
                try:
                    if not fn and self.uart and not self.vendor:
                        b=self.dev.uart_read()
                        if b:self.events.put(("rx",b))
                    if time.monotonic()-last>.4 or fn:
                        s=self.dev.status();last=time.monotonic()
                        if s["uart_dropped"] and s["uart"]:
                            self.safe_work();s["uart"]=s["armed"]=False;self.events.put(("log","UART RX overflow; capture incomplete"))
                        self.armed=s["armed"];self.uart=s["uart"];self.spi=s["spi"]
                        if not self.armed:self.vendor=None;self.ident=None
                        elif self.vendor or self.spi:self.dev.ping()
                        self.events.put(("status",s))
                except Exception as e:
                    self.uart=False;self.events.put(("log",str(e)))
            elif self.dev and self.dev.failed:self.armed=self.uart=self.spi=False;self.vendor=None;self.ident=None
            else:self.armed=self.uart=self.spi=False;self.vendor=None;self.ident=None
            if fn:self.events.put(("done",None))
    def pump(self):
        try:
            for _ in range(150):
                kind,value=self.events.get_nowait()
                if kind=="rx":
                    self.rx_count+=len(value)
                    # Keep the most recent 16 MiB; display is bounded independently.
                    self.capture.extend(value)
                    if len(self.capture)>16*1024*1024:del self.capture[:-16*1024*1024]
                    self.log.configure(state="normal")
                    if self.timestamps.get():self.log.insert("end",time.strftime("[%H:%M:%S] "),"time")
                    if self.hexrx.get():self.log.insert("end",value.hex(" ")+"\n","hex")
                    else:self.log.insert("end",self.decoder.decode(value).replace("\0","␀"))
                    if self.autoscroll.get():self.log.see("end")
                    chars=int(self.log.count("1.0","end","chars")[0])
                    if chars>200000:self.log.delete("1.0",f"1.0+{chars-150000}c")
                    self.log.configure(state="disabled");self.update_counter()
                elif kind=="tx":self.tx_count+=value;self.update_counter()
                elif kind=="done":self.busy=False
                elif kind=="status":self.update_counter();self.state.set(f"USB connected · {'Armed' if value['armed'] else 'SAFE'} · lease {value['lease_ms']} ms")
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
