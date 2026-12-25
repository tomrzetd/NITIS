// SPDX-License-Identifier: GPL-2.0-only
#pragma once
#include "protocol.hpp"

namespace nitis {
constexpr uint32_t LEASE_MS=5000;
constexpr uint32_t GPIO_MASK=(1u<<2)|(1u<<3)|(1u<<6)|(1u<<7)|(1u<<8)|(1u<<9)|
  (1u<<10)|(1u<<11)|(1u<<12)|(1u<<13)|(1u<<14)|(1u<<15)|(1u<<20)|(1u<<21);
inline bool allowed(uint8_t pin){return pin<30 && (GPIO_MASK&(1u<<pin));}
class Hal {
public:
  virtual ~Hal()=default;
  virtual uint32_t now()=0;
  virtual bool connected()=0;
  virtual void idle_ms(uint16_t)=0;
  virtual void safe()=0;
  // mode: 0 floating input, 1 output LOW, 2 output HIGH
  virtual void gpio_mode(uint8_t,uint8_t)=0;
  virtual uint8_t gpio_read(uint8_t)=0;
  virtual bool uart_open(uint32_t)=0;
  virtual void uart_close()=0;
  virtual size_t uart_tx(const uint8_t*,size_t)=0;
  virtual size_t uart_rx(uint8_t*,size_t)=0;
  virtual uint32_t uart_dropped()=0;
  virtual void service()=0;
  virtual bool spi_open(uint32_t)=0;
  virtual void spi_close()=0;
  // Fixed vendor adapters. Never erase or program flash.
  virtual bool bk_spi_enter(uint8_t*){return false;}
  virtual bool bk_uart_link(bool,uint16_t){return false;}
  virtual int jl_key(uint16_t){return -1;}
  virtual bool spi_read(uint8_t cmd,uint32_t addr,uint8_t* dst,size_t len)=0;
};
class Controller {
  Hal& h;
  bool armed=false, uart=false, spi=false;
  uint32_t last=0;
  void error(Frame& r,Status s){r.len=1;r.payload[0]=s;}
  bool renew(){tick();if(!armed)return false;last=h.now();return true;}
  // Validate the entire script before touching any pins.
  bool valid_sequence(const Frame& q){
    if(!q.len || q.len%4 || q.len>256)return false;
    uint32_t total=0;
    for(size_t i=0;i<q.len;i+=4){
      const uint8_t* p=q.payload+i;uint16_t arg=le16(p+2);
      if(p[0]==0){if(!allowed(p[1]) || arg>2)return false;}
      else if(p[0]==1){if(p[1] || arg>250)return false;total+=arg;}
      else if(p[0]==2){if(!allowed(p[1]) || arg)return false;}
      else return false;
    }
    return total<=1000;
  }
  void run_sequence(const Frame& q,Frame& r){
    if(!valid_sequence(q)){error(r,BAD_ARG);return;}
    for(size_t i=0;i<q.len;i+=4){
      tick();if(!armed){error(r,ABORTED);return;}
      const uint8_t* p=q.payload+i;uint16_t arg=le16(p+2);
      if(p[0]==0)h.gpio_mode(p[1],uint8_t(arg));
      else if(p[0]==2)r.payload[r.len++]=h.gpio_read(p[1]);
      else for(uint16_t t=0;t<arg;t++){
        h.idle_ms(1);tick();if(!armed){error(r,ABORTED);return;}
      }
    }
  }
public:
  explicit Controller(Hal& hal):h(hal){}
  void reset(){h.safe();armed=uart=spi=false;}
  void tick(){
    if(armed && (!h.connected() || uint32_t(h.now()-last)>=LEASE_MS))reset();
    if(armed)h.service();
  }
  void handle(const Frame& q,Frame& r){
    tick(); r.seq=q.seq;r.op=q.op|0x80;r.len=1;r.payload[0]=OK;
    if(q.op&0x80){error(r,UNSUPPORTED);return;}
    const uint8_t* p=q.payload;const uint16_t n=q.len;
    if(q.op==INFO){
      if(n){error(r,BAD_ARG);return;}
      const char info[]="NITIS 0.3.0 | N1 | GPIO,UARTRXTX,SEQ,SPI_READ,BK_UART,BK_SPI,JL_KEY | MANUAL_3V3";
      memcpy(r.payload+1,info,sizeof(info)-1);r.len=sizeof(info);return;
    }
    if(q.op==SAFE){if(n){error(r,BAD_ARG);return;}reset();return;}
    if(q.op==STATUS){
      if(n){error(r,BAD_ARG);return;}
      r.payload[1]=armed;r.payload[2]=uart;r.payload[3]=spi;
      const uint32_t age=uint32_t(h.now()-last);
      put32(r.payload+4,armed && age<LEASE_MS?LEASE_MS-age:0);
      put32(r.payload+8,h.uart_dropped());r.len=12;return;
    }
    if(q.op==ARM){
      if(n!=3 || memcmp(p,"3V3",3)){error(r,BAD_ARG);return;}
      if(!h.connected()){error(r,LOCKED);return;}
      reset();armed=true;last=h.now();return;
    }
    switch(q.op){
      case PING:case GPIO_MODE:case GPIO_READ:case SEQUENCE:
      case UART_OPEN:case UART_CLOSE:case UART_TX:case UART_RX:
      case SPI_OPEN:case SPI_CLOSE:case SPI_ID:case SPI_READ:case SPI_SFDP:
      case BK_SPI_ENTER:case BK_UART_LINK:case JL_KEY:break;
      default:error(r,UNSUPPORTED);return;
    }
    if(!renew()){error(r,LOCKED);return;}
    switch(q.op){
      case PING: if(n)error(r,BAD_ARG);break;
      case GPIO_MODE:
        if(n!=2 || !allowed(p[0]) || p[1]>2)error(r,BAD_ARG);
        else h.gpio_mode(p[0],p[1]);
        break;
      case GPIO_READ:
        if(n!=1 || !allowed(p[0]))error(r,BAD_ARG);
        else {r.payload[1]=h.gpio_read(p[0]);r.len=2;}
        break;
      case SEQUENCE:run_sequence(q,r);break;
      case UART_OPEN:
        if(n!=4 || le32(p)<1200 || le32(p)>1000000){error(r,BAD_ARG);break;}
        h.uart_close();uart=h.uart_open(le32(p));if(!uart)error(r,IO_ERROR);
        break;
      case UART_CLOSE:
        if(n)error(r,BAD_ARG);else{h.uart_close();uart=false;}break;
      case UART_TX:
        if(!uart){error(r,BAD_STATE);break;}
        if(!n){error(r,BAD_ARG);break;}
        put16(r.payload+1,uint16_t(h.uart_tx(p,n)));r.len=3;break;
      case UART_RX:
        if(!uart){error(r,BAD_STATE);break;}
        if(n!=2 || !le16(p) || le16(p)>MAX_PAYLOAD-1){error(r,BAD_ARG);break;}
        r.len=uint16_t(1+h.uart_rx(r.payload+1,le16(p)));break;
      case BK_SPI_ENTER:
        if(n){error(r,BAD_ARG);break;}
        h.safe();uart=spi=false;
        if(h.bk_spi_enter(r.payload+1)){spi=true;r.len=4;}
        else{reset();error(r,IO_ERROR);}
        break;
      case BK_UART_LINK:
        if(n!=3 || p[0]>1 || le16(p+1)<100 || le16(p+1)>3500){error(r,BAD_ARG);break;}
        h.safe();uart=spi=false;
        if(h.bk_uart_link(p[0]!=0,le16(p+1)))uart=true;
        else{reset();error(r,IO_ERROR);}
        break;
      case JL_KEY:{
        if(n!=2 || le16(p)<100 || le16(p)>3000){error(r,BAD_ARG);break;}
        h.safe();uart=spi=false;
        int result=h.jl_key(le16(p));
        reset();
        if(result<0 || !h.connected())error(r,IO_ERROR);
        else {r.payload[1]=uint8_t(result);r.len=2;return;}
        break;}
      case SPI_OPEN:
        if(n!=4 || le32(p)<100000 || le32(p)>2000000){error(r,BAD_ARG);break;}
        h.spi_close();spi=h.spi_open(le32(p));if(!spi)error(r,IO_ERROR);
        break;
      case SPI_CLOSE:
        if(n)error(r,BAD_ARG);else{h.spi_close();spi=false;}break;
      case SPI_ID:
        if(n){error(r,BAD_ARG);break;}
        if(!spi){error(r,BAD_STATE);break;}
        if(h.spi_read(0x9f,0,r.payload+1,3))r.len=4;else error(r,IO_ERROR);
        break;
      case SPI_READ:case SPI_SFDP:{
        if(!spi){error(r,BAD_STATE);break;}
        if(n!=6){error(r,BAD_ARG);break;}
        uint32_t a=le32(p);uint16_t count=le16(p+4);
        if(!count || count>480 || a>=0x1000000 || count>0x1000000-a){error(r,BAD_ARG);break;}
        if(h.spi_read(q.op==SPI_READ?0x03:0x5a,a,r.payload+1,count))r.len=1+count;
        else error(r,IO_ERROR);
        break;
      }
      default:break;
    }
    tick();
    // If the host went away mid-operation, never claim success.
    if(!armed && r.payload[0]==OK) error(r,ABORTED);
  }
};
}
