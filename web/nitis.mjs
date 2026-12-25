// SPDX-License-Identifier: GPL-2.0-only
export const OP=Object.freeze({INFO:1,ARM:2,SAFE:3,STATUS:4,PING:5,GPIO_MODE:16,GPIO_READ:17,SEQUENCE:18,UART_OPEN:32,UART_CLOSE:33,UART_TX:34,UART_RX:35,SPI_OPEN:48,SPI_CLOSE:49,SPI_ID:50,SPI_READ:51,SPI_SFDP:52,BK_SPI_ENTER:64,BK_UART_LINK:65,JL_KEY:66});
const MAX=512, CAP=526;
export const le16=n=>Uint8Array.of(n&255,n>>>8&255);
export const le32=n=>Uint8Array.of(n&255,n>>>8&255,n>>>16&255,n>>>24&255);
const read16=(b,i=0)=>b[i]|b[i+1]<<8;
const read32=(b,i=0)=>(b[i]|b[i+1]<<8|b[i+2]<<16|b[i+3]<<24)>>>0;
export function crc16(data){let c=65535;for(const b of data){c^=b<<8;for(let i=0;i<8;i++)c=((c&32768)?(c<<1)^0x1021:c<<1)&65535;}return c;}
export function cobsEncode(raw){
  const out=[0];let pos=0,code=1;
  for(const b of raw){
    if(b===0){out[pos]=code;pos=out.length;out.push(0);code=1;}
    else{out.push(b);if(++code===255){out[pos]=code;pos=out.length;out.push(0);code=1;}}
  }out[pos]=code;return Uint8Array.from(out);
}
export function cobsDecode(data){
  let i=0;const out=[];
  while(i<data.length){
    const code=data[i++];if(!code||i+code-1>data.length)throw Error("invalid COBS");
    for(let j=1;j<code;j++){const b=data[i++];if(!b)throw Error("embedded delimiter");out.push(b);}
    if(code!==255&&i<data.length)out.push(0);
  }return Uint8Array.from(out);
}
export function pack(op,seq,p=new Uint8Array()){
  if(p.length>MAX)throw Error("payload too large");
  const raw=Uint8Array.of(78,1,op,...le16(seq),...le16(p.length),...p);
  return Uint8Array.of(...cobsEncode(Uint8Array.of(...raw,...le16(crc16(raw)))),0);
}
export function unpack(encoded){
  const b=cobsDecode(encoded);
  if(b.length<9||b[0]!==78||b[1]!==1||read16(b,5)>MAX||b.length!==read16(b,5)+9||crc16(b.subarray(0,-2))!==read16(b,b.length-2))throw Error("invalid N1 frame");
  return {op:b[2],seq:read16(b,3),data:b.slice(7,-2)};
}
export class Decoder{
  constructor(){this.buf=[];this.drop=false;}
  feed(data){
    const frames=[];
    for(const b of data){
      if(!b){if(!this.drop&&this.buf.length){try{frames.push(unpack(Uint8Array.from(this.buf)));}catch{}}
        this.buf=[];this.drop=false;
      }else if(!this.drop){if(this.buf.length>=CAP){this.buf=[];this.drop=true;}else this.buf.push(b);}
    }return frames;
  }
}
export const GPIO_PINS=[2,3,...Array.from({length:10},(_,i)=>i+6),20,21];
export function encodeSequence(steps){
  if(!Array.isArray(steps)||!steps.length||steps.length>64)throw Error("1–64 steps");
  let budget=0;const out=[];
  for(const s of steps){
    if(s.op==="wait"){
      if(!Number.isInteger(s.ms)||s.ms<0||s.ms>250)throw Error("wait 0–250 ms");
      budget+=s.ms;out.push(1,0,...le16(s.ms));
    }else if(s.op==="mode"||s.op==="sample"){
      if(!GPIO_PINS.includes(s.pin))throw Error("pin not allowed");
      if(s.op==="sample")out.push(2,s.pin,0,0);
      else{const mode=["input","low","high"].indexOf(s.mode);if(mode<0)throw Error("invalid mode");out.push(0,s.pin,mode,0);}
    }else throw Error("unknown sequence op");
  }
  if(budget>1000)throw Error("sequence duration exceeds 1000 ms");return Uint8Array.from(out);
}
export class Nitis{
  constructor(port){this.port=port;this.seq=0;this.pending=null;this.failed=false;this.chain=Promise.resolve();this.decoder=new Decoder();}
  static async connect(){
    if(!navigator.serial)throw Error("Web Serial needs Chromium/Edge over HTTPS or localhost");
    const port=await navigator.serial.requestPort();
    const dev=new Nitis(port);
    try{
      await port.open({baudRate:115200});await port.setSignals({dataTerminalReady:true});
      dev.reader=port.readable.getReader();dev.writer=port.writable.getWriter();dev.readTask=dev.readLoop();return dev;
    }catch(e){await dev.close();throw e;}
  }
  async readLoop(){
    try{
      while(true){const {value,done}=await this.reader.read();if(done)break;
        for(const f of this.decoder.feed(value)){
          const p=this.pending;if(p&&f.seq===p.seq&&f.op===p.op){
            clearTimeout(p.timer);this.pending=null;p.resolve(f.data);
          }
        }
      }
      this.fail(Error("serial stream ended"));
    }catch(e){this.fail(e);}finally{this.reader.releaseLock();}
  }
  fail(e){this.failed=true;const p=this.pending;if(p){clearTimeout(p.timer);this.pending=null;p.reject(e);}}
  call(op,payload=new Uint8Array()){
    const job=this.chain.then(()=>this.request(op,payload));
    this.chain=job.catch(()=>{});return job;
  }
  async request(op,payload){
    if(this.failed||!this.writer)throw Error("session uncertain; disconnect/reconnect");
    const seq=this.seq=(this.seq+1)&65535;
    const result=new Promise((resolve,reject)=>{
      this.pending={seq,op:op|128,resolve,reject,timer:setTimeout(()=>this.fail(Error("N1 timeout; request not retried")),5000)};
    });
    // Attach a handler immediately; USB write may finish after timeout.
    result.catch(()=>{});
    try{await Promise.race([this.writer.write(pack(op,seq,payload)),result]);}
    catch(e){this.fail(e);throw e;}
    const data=await result;
    if(!data.length){this.fail(Error("empty N1 response"));throw Error("empty response");}
    if(data[0])throw Error("NITIS status "+data[0]+" ("+["OK","bad argument","locked","bad state","unsupported","aborted","I/O error"][data[0]]+")");
    return data.slice(1);
  }
  info(){return this.call(OP.INFO).then(b=>new TextDecoder().decode(b));}
  async status(){const b=await this.call(OP.STATUS);if(b.length!==11)throw Error("invalid status");return {armed:!!b[0],uart:!!b[1],spi:!!b[2],lease:read32(b,3),dropped:read32(b,7)};}
  arm(confirmed){if(confirmed!==true)throw Error("measure and confirm 3.3 V I/O");return this.call(OP.ARM,new TextEncoder().encode("3V3"));}
  safe(){return this.call(OP.SAFE);}
  mode(pin,mode){if(!GPIO_PINS.includes(pin)||![0,1,2].includes(mode))throw Error("invalid GPIO");return this.call(OP.GPIO_MODE,Uint8Array.of(pin,mode));}
  async gpio(pin){return (await this.call(OP.GPIO_READ,Uint8Array.of(pin)))[0];}
  sequence(steps){return this.call(OP.SEQUENCE,encodeSequence(steps));}
  uartOpen(baud){if(!Number.isInteger(baud)||baud<1200||baud>1000000)throw Error("invalid baud");return this.call(OP.UART_OPEN,le32(baud));}
  uartClose(){return this.call(OP.UART_CLOSE);}
  uartRead(){return this.call(OP.UART_RX,le16(511));}
  async uartSend(data){
    const end=performance.now()+10000;let offset=0;
    while(offset<data.length){
      if(performance.now()>end)throw Error("UART TX incomplete");
      const part=data.subarray(offset,offset+512),r=await this.call(OP.UART_TX,part);
      if(r.length!==2||read16(r)>part.length)throw Error("invalid TX count");
      const n=read16(r);offset+=n;if(n===0)await new Promise(r=>setTimeout(r,5));
    }return offset;
  }
  bkSpiEnter(){return this.call(OP.BK_SPI_ENTER);}
  bkUartLink(cen=false,ms=3500){return this.call(OP.BK_UART_LINK,Uint8Array.of(cen?1:0,...le16(ms)));}
  jlKey(ms=3000){return this.call(OP.JL_KEY,le16(ms));}
  spiOpen(hz){if(!Number.isInteger(hz)||hz<100000||hz>2000000)throw Error("invalid clock");return this.call(OP.SPI_OPEN,le32(hz));}
  spiClose(){return this.call(OP.SPI_CLOSE);}
  async spiId(){const id=await this.call(OP.SPI_ID);if(id.length!==3||id.every(b=>b===0)||id.every(b=>b===255))throw Error("no plausible JEDEC ID");return id;}
  async spiRead(addr,n,sfdp=false){
    if(!Number.isInteger(addr)||!Number.isInteger(n)||addr<0||n<1||n>480||addr+n>0x1000000)throw Error("invalid 24-bit range");
    const b=await this.call(sfdp?OP.SPI_SFDP:OP.SPI_READ,Uint8Array.of(...le32(addr),...le16(n)));
    if(b.length!==n)throw Error("short read");return b;
  }
  async close(){
    if(this.writer&&!this.failed){try{await this.safe();}catch{}}
    this.fail(Error("closed"));
    if(this.reader){try{await this.reader.cancel();}catch{}}
    if(this.readTask)await this.readTask;
    if(this.writer){try{await this.writer.abort();}catch{}try{this.writer.releaseLock();}catch{}}
    try{await this.port.close();}catch{}
  }
}
