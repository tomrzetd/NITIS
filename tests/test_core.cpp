// SPDX-License-Identifier: GPL-2.0-only
#include "controller.hpp"
#include <cassert>
#include <cstdio>
#include <vector>
using namespace nitis;
struct Fake : Hal {
  uint32_t ms=0;bool online=true,u=false,s=false;unsigned resets=0,writes=0;
  uint8_t pin[30]{},last_cmd=0;uint32_t last_addr=0;
  uint32_t disconnect_at=0;
  uint32_t now() override{return ms;}
  bool connected() override{return online && (!disconnect_at || ms<disconnect_at);}
  void idle_ms(uint16_t n) override{ms+=n;}
  void safe() override{++resets;memset(pin,0,sizeof(pin));u=s=false;}
  void gpio_mode(uint8_t p,uint8_t m) override{pin[p]=m;++writes;}
  uint8_t gpio_read(uint8_t p) override{return pin[p]==2;}
  bool uart_open(uint32_t) override{u=true;return true;}
  void uart_close() override{u=false;}
  size_t uart_tx(const uint8_t*,size_t n) override{return n>3?3:n;}
  size_t uart_rx(uint8_t* out,size_t n) override{if(n)out[0]=0xb7;return n?1:0;}
  uint32_t uart_dropped() override{return 123;}
  void service() override{}
  bool spi_open(uint32_t) override{s=true;return true;}
  void spi_close() override{s=false;}
  bool bk_spi_enter(uint8_t* p) override{s=true;p[0]=0xef;p[1]=0x40;p[2]=0x15;return true;}
  bool bk_uart_link(bool,uint16_t ms) override{u=true;this->ms+=ms;return true;}
  int jl_key(uint16_t) override{return 1;}
  bool spi_read(uint8_t cmd,uint32_t addr,uint8_t* out,size_t n) override{
    last_cmd=cmd;last_addr=addr;
    for(size_t i=0;i<n;i++)out[i]=uint8_t(addr+i);
    return true;
  }
};
Frame request(uint8_t op,std::initializer_list<uint8_t> p={}){
  Frame q;q.op=op;q.seq=19;q.len=uint16_t(p.size());size_t i=0;
  for(auto b:p)q.payload[i++]=b;
  return q;
}
Frame call(Controller& c,Frame q){Frame r;c.handle(q,r);assert(r.op==(q.op|128) && r.seq==q.seq);return r;}
void ok(Controller& c,Frame q){assert(call(c,q).payload[0]==OK);}
void err(Controller& c,Frame q,Status code){assert(call(c,q).payload[0]==code);}
void codec(){
  assert(crc16(reinterpret_cast<const uint8_t*>("123456789"),9)==0x29b1);
  Frame a,b;uint8_t enc[WIRE_CAP];
  for(size_t len=0;len<=MAX_PAYLOAD;len++){
    a.op=UART_TX;a.seq=62341;a.len=uint16_t(len);
    for(size_t i=0;i<len;i++)a.payload[i]=uint8_t(i*13+len);
    size_t n=pack(a,enc,sizeof(enc));assert(n && enc[n-1]==0);
    assert(unpack(enc,n-1,b));assert(a.op==b.op && a.seq==b.seq && a.len==b.len && !memcmp(a.payload,b.payload,len));
    uint8_t raw[RAW_CAP];size_t rn=cobs_decode(enc,n-1,raw,sizeof(raw));raw[rn-1]^=1;
    size_t bad=cobs_encode(raw,rn,enc,sizeof(enc));assert(!unpack(enc,bad,b));
  }
  Decoder d;for(size_t i=0;i<WIRE_CAP+40;i++)assert(!d.feed(1,b));assert(!d.feed(0,b));
  size_t n=pack(a,enc,sizeof(enc));for(size_t i=0;i<n-1;i++)assert(!d.feed(enc[i],b));assert(d.feed(0,b));
  assert(pack(a,enc,1)==0);
}
void controller(){
  Fake h; Controller c(h);c.reset();
  err(c,request(GPIO_MODE,{2,2}),LOCKED);assert(!h.writes);
  err(c,request(ARM,{1,2,3}),BAD_ARG);
  ok(c,request(ARM,{'3','V','3'}));
  err(c,request(GPIO_MODE,{22,2}),BAD_ARG);
  err(c,request(GPIO_MODE,{255,2}),BAD_ARG);
  err(c,request(GPIO_MODE,{0,2}),BAD_ARG);
  err(c,request(SEQUENCE,{0,2,2,0,0,19,1,0}),BAD_ARG);assert(!h.writes);
  err(c,request(SEQUENCE,{1,0,251,0}),BAD_ARG);
  auto r=call(c,request(SEQUENCE,{0,2,2,0,1,0,250,0,2,2,0,0,0,2,0,0}));
  assert(r.payload[0]==OK && r.len==2 && r.payload[1]==1 && h.pin[2]==0 && h.ms==250);
  ok(c,request(GPIO_MODE,{20,1}));assert(h.pin[20]==1);
  h.ms+=LEASE_MS;c.tick();assert(h.pin[20]==0 && !call(c,request(STATUS)).payload[1]);
  ok(c,request(ARM,{'3','V','3'}));h.disconnect_at=h.ms+5;
  err(c,request(SEQUENCE,{0,2,2,0,1,0,30,0}),ABORTED);assert(h.pin[2]==0);
  h.disconnect_at=0;ok(c,request(ARM,{'3','V','3'}));
  err(c,request(UART_TX,{1,2,3}),BAD_STATE);
  ok(c,request(UART_OPEN,{0x00,0xc2,0x01,0x00}));
  r=call(c,request(UART_TX,{1,2,3,4}));assert(r.len==3 && le16(r.payload+1)==3);
  r=call(c,request(UART_RX,{1,0}));assert(r.len==2 && r.payload[1]==0xb7);
  err(c,request(UART_RX,{0,2}),BAD_ARG);
  ok(c,request(SPI_OPEN,{0x40,0x42,0x0f,0}));
  r=call(c,request(SPI_ID));assert(r.len==4 && h.last_cmd==0x9f);
  r=call(c,request(SPI_SFDP,{0,0,0,0,4,0}));assert(r.len==5 && h.last_cmd==0x5a);
  r=call(c,request(SPI_READ,{0xfe,0xff,0xff,0,2,0}));assert(r.len==3 && h.last_addr==0xfffffe);
  err(c,request(SPI_READ,{0xff,0xff,0xff,0,2,0}),BAD_ARG);
  err(c,request(SPI_READ,{0,0,0,1,1,0}),BAD_ARG);
  err(c,request(53),UNSUPPORTED);
  ok(c,request(SAFE));assert(!h.u && !h.s);
  err(c,request(BK_SPI_ENTER),LOCKED);
  ok(c,request(ARM,{'3','V','3'}));
  err(c,request(BK_UART_LINK,{1,0,0}),BAD_ARG);
  ok(c,request(BK_UART_LINK,{1,100,0}));assert(h.u&&!h.s);
  r=call(c,request(BK_SPI_ENTER));assert(r.len==4&&r.payload[1]==0xef&&h.s&&!h.u);
  r=call(c,request(JL_KEY,{100,0}));assert(r.len==2&&r.payload[0]==OK&&r.payload[1]==1&&!h.u&&!h.s);
  err(c,request(JL_KEY,{100,0}),LOCKED);
  h.ms=0xffffff00;ok(c,request(ARM,{'3','V','3'}));h.ms+=4999;c.tick();assert(call(c,request(STATUS)).payload[1]);h.ms+=1;c.tick();assert(!call(c,request(STATUS)).payload[1]);
}
int main(){codec();controller();puts("C++ core: codec, bounds, lease wrap, disconnect, GPIO, UART, SPI passed");}
