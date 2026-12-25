// SPDX-License-Identifier: GPL-2.0-only
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace nitis {
constexpr size_t MAX_PAYLOAD = 512;
enum Op : uint8_t {
  INFO=1, ARM=2, SAFE=3, STATUS=4, PING=5,
  GPIO_MODE=16, GPIO_READ=17, SEQUENCE=18,
  UART_OPEN=32, UART_CLOSE=33, UART_TX=34, UART_RX=35,
  SPI_OPEN=48, SPI_CLOSE=49, SPI_ID=50, SPI_READ=51, SPI_SFDP=52, BK_SPI_ENTER=64, BK_UART_LINK=65, JL_KEY=66
};
enum Status : uint8_t { OK=0, BAD_ARG=1, LOCKED=2, BAD_STATE=3, UNSUPPORTED=4, ABORTED=5, IO_ERROR=6 };

inline uint16_t le16(const uint8_t* p) { return uint16_t(p[0]) | uint16_t(p[1])<<8; }
inline uint32_t le32(const uint8_t* p) { return uint32_t(le16(p)) | uint32_t(le16(p+2))<<16; }
inline void put16(uint8_t* p,uint16_t v) {p[0]=v&255;p[1]=v>>8;}
inline void put32(uint8_t* p,uint32_t v) {put16(p,v&65535);put16(p+2,v>>16);}
inline uint16_t crc16(const uint8_t* p,size_t n) {
  uint16_t c=0xffff;
  while(n--) {c^=uint16_t(*p++)<<8; for(int i=0;i<8;i++) c=(c&0x8000)?uint16_t((c<<1)^0x1021):uint16_t(c<<1);}
  return c;
}
inline size_t cobs_encode(const uint8_t* in,size_t n,uint8_t* out,size_t cap) {
  if(!cap) return 0;
  size_t pos=1, code_pos=0; uint8_t code=1;
  for(size_t i=0;i<n;i++) {
    if(in[i]==0) {
      out[code_pos]=code; if(pos>=cap) return 0;
      code_pos=pos++; code=1;
    } else {
      if(pos>=cap) return 0;
      out[pos++]=in[i]; code++;
      if(code==255) {out[code_pos]=code; if(pos>=cap) return 0; code_pos=pos++; code=1;}
    }
  }
  out[code_pos]=code; return pos;
}
inline size_t cobs_decode(const uint8_t* in,size_t n,uint8_t* out,size_t cap) {
  size_t pos=0,i=0;
  while(i<n) {
    uint8_t code=in[i++]; if(!code || size_t(code-1)>n-i || size_t(code-1)>cap-pos) return 0;
    for(unsigned j=1;j<code;j++) {if(!in[i])return 0;out[pos++]=in[i++];}
    if(code!=255 && i<n) {if(pos>=cap)return 0;out[pos++]=0;}
  }
  return pos;
}
struct Frame {
  uint8_t op=0; uint16_t seq=0,len=0; uint8_t payload[MAX_PAYLOAD]{};
};
// Exact raw format: N, version, opcode, seq LE16, len LE16, payload, CRC LE16.
constexpr size_t RAW_CAP = MAX_PAYLOAD+9;
constexpr size_t WIRE_CAP = RAW_CAP + RAW_CAP/254 + 3;
inline size_t pack(const Frame& f,uint8_t* out,size_t cap) {
  if(f.len>MAX_PAYLOAD || cap<2) return 0;
  uint8_t raw[RAW_CAP];
  raw[0]='N';raw[1]=1;raw[2]=f.op;put16(raw+3,f.seq);put16(raw+5,f.len);
  memcpy(raw+7,f.payload,f.len);put16(raw+7+f.len,crc16(raw,7+f.len));
  size_t n=cobs_encode(raw,9+f.len,out,cap-1);
  if(!n) return 0;
  out[n++]=0;return n;
}
inline bool unpack(const uint8_t* data,size_t len,Frame& f) {
  uint8_t raw[RAW_CAP];size_t n=cobs_decode(data,len,raw,sizeof(raw));
  if(n<9 || raw[0]!='N' || raw[1]!=1) return false;
  uint16_t count=le16(raw+5);
  if(count>MAX_PAYLOAD || n!=size_t(count)+9 || crc16(raw,n-2)!=le16(raw+n-2)) return false;
  f.op=raw[2];f.seq=le16(raw+3);f.len=count;memcpy(f.payload,raw+7,count);return true;
}
class Decoder {
  uint8_t buf[WIRE_CAP];size_t used=0;bool dropping=false;
public:
  void reset(){used=0;dropping=false;}
  bool feed(uint8_t c,Frame& f) {
    if(!c){bool ok=!dropping && used && unpack(buf,used,f);reset();return ok;}
    if(dropping)return false;
    if(used==sizeof(buf)){dropping=true;return false;}
    buf[used++]=c;return false;
  }
};
}
