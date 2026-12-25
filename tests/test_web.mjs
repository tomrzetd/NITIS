// SPDX-License-Identifier: GPL-2.0-only
import assert from "node:assert/strict";
import {pack,unpack,crc16,cobsDecode,cobsEncode,Decoder,encodeSequence} from "../web/nitis.mjs";
assert.equal(crc16(new TextEncoder().encode("123456789")),0x29b1);
assert.equal(Buffer.from(pack(16,0x1234,Uint8Array.of(2,0))).toString("hex"),"074e01103412020202038aa600");
for(let n=0;n<=512;n++){
  const data=Uint8Array.from({length:n},(_,i)=>(i*13+n)&255);
  const frame=pack(34,12345,data);
  assert.deepEqual(unpack(frame.slice(0,-1)),{op:34,seq:12345,data});
  const bad=cobsDecode(frame.slice(0,-1));bad[bad.length-1]^=1;
  assert.throws(()=>unpack(cobsEncode(bad)));
  const d=new Decoder();assert.deepEqual(d.feed(frame.slice(0,4)),[]);assert.deepEqual(d.feed(frame.slice(4)),[{op:34,seq:12345,data}]);
}
const d=new Decoder();assert.deepEqual(d.feed(new Uint8Array(800).fill(1)),[]);assert.deepEqual(d.feed(Uint8Array.of(0,...pack(1,2))),[{op:1,seq:2,data:new Uint8Array()}]);
assert.deepEqual([...encodeSequence([{op:"mode",pin:2,mode:"high"},{op:"wait",ms:3}])],[0,2,2,0,1,0,3,0]);
assert.throws(()=>encodeSequence([{op:"mode",pin:19,mode:"high"}]));
assert.throws(()=>encodeSequence(Array(5).fill({op:"wait",ms:250})));
console.log("JS N1 cross-language vector, 513 lengths, corrupted frames, stream recovery, sequence bounds passed");
