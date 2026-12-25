// SPDX-License-Identifier: GPL-2.0-only
import {Nitis,GPIO_PINS} from "./nitis.mjs";
const $=id=>document.getElementById(id);
let dev=null,working=false,uart=false,spi=false,armed=false,cancel=false,pollTimer=null,polling=false,safeRequested=false;
let rxCount=0,txCount=0,rxSave=[],saved=0,history=[],histpos=0;
const decoder=new TextDecoder();
const counter=()=>{$("counter").textContent=`RX ${rxCount} B · TX ${txCount} B · 8N1`;};
const hex=b=>Array.from(b,x=>x.toString(16).padStart(2,"0")).join(" ");
function log(msg){const el=$("events");el.textContent=(el.textContent+"\n"+new Date().toLocaleTimeString()+" "+msg).slice(-8000);el.scrollTop=el.scrollHeight;}
function append(data){const el=$("terminal");rxCount+=data.length;rxSave.push(data);saved+=data.length;
  while(saved>16*1024*1024){saved-=rxSave.shift().length;}
  el.textContent=(el.textContent+($("time").checked?"["+new Date().toLocaleTimeString()+"] ":"")+($("hexrx").checked?hex(data)+"\n":decoder.decode(data,{stream:true}))).slice(-60000);
  if($("scroll").checked)el.scrollTop=el.scrollHeight;counter();}
function download(data,name){const url=URL.createObjectURL(new Blob(data,{type:"application/octet-stream"}));const a=document.createElement("a");a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);}

function controls(){
  const active=!!dev&&!dev.failed,ready=active&&!working&&armed&&$("confirm").checked;
  $("connect").disabled=!!dev||working;$("disconnect").disabled=!dev||working;
  $("arm").disabled=!active||working||!$("confirm").checked;
  $("safe").disabled=!dev; // abort flag checked between backup chunks
  for(const id of ["input","low","high","read","run","uartOpen","spiOpen","bkspi","jlkey"])$(id).disabled=!ready;
  for(const id of ["uartClose","send"])$(id).disabled=!ready||!uart;
  for(const id of ["spiClose","jedec","sfdp","backup"])$(id).disabled=!ready||!spi;
  $("cancel").disabled=!working;
}
async function sync(){
  if(!dev||dev.failed)return;
  const s=await dev.status();armed=s.armed;uart=s.uart;spi=s.spi;
  $("lease").textContent=armed?`Armed · ${Math.ceil(s.lease/1000)} s lease`:"SAFE · pins released";
  if(s.dropped&&uart){log("UART buffer dropped "+s.dropped+" bytes; capture incomplete");await dev.uartClose();uart=false;}
  controls();
}
async function task(fn){
  if(working)return;working=true;cancel=false;controls();
  try{await fn();await sync();}
  catch(e){log(e.message||String(e));if(dev?.failed){armed=uart=spi=false;$("status").textContent="Session uncertain — reconnect";}}
  finally{if(safeRequested){safeRequested=false;try{if(dev&&!dev.failed){await dev.safe();await sync();log("SAFE");}}catch(e){log("SAFE request failed: "+e.message);}}working=false;controls();}
}
function poll(){
  if(pollTimer)clearTimeout(pollTimer);
  pollTimer=setTimeout(async()=>{
    if(dev&&!working&&!polling&&!dev.failed){
      polling=true;
      try{if(uart){const data=await dev.uartRead();if(data.length)append(data);}
        if(spi&&!uart)await dev.call(5);
        if(!uart||Date.now()-(poll.last||0)>500){await sync();poll.last=Date.now();}}
      catch(e){log(e.message);uart=false;try{await sync();}catch{}}
      finally{polling=false;}
    }
    if(dev)poll();
  },uart?25:500);
}
async function waitPoll(){while(polling)await new Promise(r=>setTimeout(r,10));}
$("connect").onclick=()=>task(async()=>{
  const d=await Nitis.connect();
  try{const info=await d.info();dev=d;$("status").textContent=info;log("Connected");poll();}
  catch(e){await d.close();throw e;}
});
$("disconnect").onclick=()=>task(async()=>{await waitPoll();clearTimeout(pollTimer);await dev.close();dev=null;armed=uart=spi=false;$("status").textContent="Disconnected";$("lease").textContent="Pins not armed";});
$("confirm").onchange=()=>{if(!$("confirm").checked&&armed&&dev)$("safe").click();controls();};
$("arm").onclick=()=>task(async()=>{await waitPoll();await dev.arm($("confirm").checked);log("Session armed: manual voltage confirmation");});
$("safe").onclick=async()=>{
  cancel=true;if(!dev)return;
  if(working){safeRequested=true;return;} // handled at the end of the in-flight operation
  await task(async()=>{await waitPoll();await dev.safe();log("SAFE");});
};
for(const pin of GPIO_PINS){
  const opt=new Option("GP"+pin,pin);$("gpioPin").add(opt);
  const b=document.createElement("button");b.textContent="GP"+pin;b.setAttribute("aria-pressed","false");
  b.onclick=()=>{$("gpioPin").value=String(pin);selectPin();};$("pins").append(b);
}
function selectPin(){[...$("pins").children].forEach((b,i)=>b.setAttribute("aria-pressed",String(GPIO_PINS[i]===Number($("gpioPin").value))));}
$("gpioPin").onchange=selectPin;selectPin();
for(const [id,m] of [["input",0],["low",1],["high",2]])$(id).onclick=()=>task(async()=>{await waitPoll();await dev.mode(Number($("gpioPin").value),m);$("gpioResult").textContent="GP"+$("gpioPin").value+" "+id.toUpperCase();});
$("read").onclick=()=>task(async()=>{await waitPoll();$("gpioResult").textContent="Sample: "+await dev.gpio(Number($("gpioPin").value));});
$("run").onclick=()=>task(async()=>{await waitPoll();$("seqResult").textContent="Samples: "+JSON.stringify([...await dev.sequence(JSON.parse($("sequence").value))]);});
$("uartOpen").onclick=()=>task(async()=>{await waitPoll();await dev.uartOpen(Number($("baud").value));log("UART opened");});
$("uartClose").onclick=()=>task(async()=>{await waitPoll();await dev.uartClose();log("UART closed");});
$("clear").onclick=()=>{$("terminal").textContent="";rxCount=txCount=saved=0;rxSave=[];decoder.decode();counter();};
$("copy").onclick=()=>navigator.clipboard.writeText($("terminal").textContent).catch(e=>log(e.message));
$("saveRx").onclick=()=>download(rxSave,"nitis-uart-last16MiB.bin");
$("hexrx").onchange=()=>decoder.decode();
$("bkspi").onclick=()=>task(async()=>{await waitPoll();if(!$("cen").checked)throw Error("Confirm GP20 CEN wiring");if(!confirm("Verify SPI and CEN pinout; target separately powered and isolated."))return;const id=await dev.bkSpiEnter();if(id.length!==3)throw Error("Invalid JEDEC");$("vresult").textContent="BK SPI JEDEC "+hex(id)+"; use SPI Backup + verify with known capacity.";});
$("jlkey").onclick=()=>task(async()=>{await waitPoll();if(!confirm("GP8 D+ clock / GP9 D− data through protected open-drain; target USB data isolated from PC, external pullups verified?"))return;const b=await dev.jlKey();$("vresult").textContent=b[0]===1?"Candidate ACK; hand off target USB to PC and use native JL INQUIRY.":"No ACK";});

$("send").onclick=()=>task(async()=>{
  await waitPoll();const t=$("sendText").value,e=$("eol").value;let data;
  if(e==="hex"){const s=t.replace(/\s+/g,"");if(!/^(?:[0-9a-fA-F]{2})+$/.test(s))throw Error("invalid hex");data=Uint8Array.from(s.match(/../g),x=>parseInt(x,16));}
  else data=new TextEncoder().encode(t+({cr:"\r",lf:"\n",crlf:"\r\n",none:""}[e]));
  if(data.length>512)throw Error("terminal send limited to 512 bytes");txCount+=await dev.uartSend(data);counter();if(t){history.push(t);if(history.length>100)history.shift();histpos=history.length;}$("sendText").value="";
});
$("sendText").onkeydown=e=>{if(e.key==="Enter"&&!$("send").disabled)$("send").click();else if(e.key==="ArrowUp"||e.key==="ArrowDown"){e.preventDefault();histpos=Math.min(history.length,Math.max(0,histpos+(e.key==="ArrowUp"?-1:1)));$("sendText").value=history[histpos]||"";}};
$("spiOpen").onclick=()=>task(async()=>{await waitPoll();await dev.spiOpen(Number($("clock").value));log("SPI opened");});
$("spiClose").onclick=()=>task(async()=>{await waitPoll();await dev.spiClose();});
$("jedec").onclick=()=>task(async()=>{await waitPoll();$("spiResult").textContent="JEDEC: "+hex(await dev.spiId());});
$("sfdp").onclick=()=>task(async()=>{await waitPoll();$("spiResult").textContent=hex(await dev.spiRead(0,256,true));});
$("cancel").onclick=()=>{cancel=true;};
$("backup").onclick=()=>task(async()=>{
  await waitPoll();const size=Number($("size").value);
  if(!Number.isInteger(size)||size<1||size>0x1000000)throw Error("specify verified capacity, <=16 MiB");
  $("backupResult").textContent="Reading…";$("progress").max=size*2;$("progress").value=0;
  try{
    if(uart){await dev.uartClose();uart=false;}
    const id=hex(await dev.spiId()),buf=new Uint8Array(size);
    for(let pass=0;pass<2;pass++){
      if(pass&&hex(await dev.spiId())!==id)throw Error("JEDEC changed");
      for(let a=0;a<size;a+=480){
        if(cancel)throw Error("backup cancelled");
        const b=await dev.spiRead(a,Math.min(480,size-a));
        if(pass){for(let i=0;i<b.length;i++)if(buf[a+i]!==b[i])throw Error("verify mismatch at "+(a+i).toString(16));}
        else buf.set(b,a);
        $("progress").value=pass*size+a+b.length;
        $("backupResult").textContent=(pass?"Verifying ":"Reading ")+(a+b.length)+"/"+size;
      }
    }
    if(cancel)throw Error("backup cancelled");
    const sha=hex(new Uint8Array(await crypto.subtle.digest("SHA-256",buf))).replaceAll(" ","");
    if(cancel)throw Error("backup cancelled");
    const url=URL.createObjectURL(new Blob([buf],{type:"application/octet-stream"}));const a=document.createElement("a");a.href=url;a.download="nitis-"+id.replaceAll(" ","")+"-"+size+".bin";a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);
    $("backupResult").textContent="Verified; download requested. SHA-256 "+sha;
  }catch(e){$("backupResult").textContent=e.message;throw e;}
  finally{if(!dev.failed)await dev.safe();}
});
window.addEventListener("pagehide",()=>{if(dev)dev.close();}); // best effort; device lease is fallback
if("serviceWorker" in navigator)navigator.serviceWorker.register("./sw.js").catch(e=>log("Offline cache: "+e.message));
controls();
