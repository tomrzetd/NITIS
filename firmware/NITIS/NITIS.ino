// SPDX-License-Identifier: GPL-2.0-only
#include <Arduino.h>
#include "hardware/gpio.h"
#include "hardware/uart.h"
#include "hardware/spi.h"
#include "hardware/irq.h"
#include "hardware/sync.h"
#include "hardware/pio.h"
#include "hardware/pio_instructions.h"
#include "hardware/clocks.h"
#include "controller.hpp"

using namespace nitis;
class PicoHal final : public Hal {
  bool u=false,s=false;
  static constexpr size_t N=16384;
  static PicoHal* active;
  static void irq_rx(){if(active)active->drain();}
  uint8_t rx[N]{};
  volatile size_t head=0,tail=0;
  volatile uint32_t dropped=0;
  void floating(uint8_t pin) {
    gpio_init(pin);gpio_set_dir(pin,GPIO_IN);gpio_disable_pulls(pin);
  }
public:
  uint32_t now() override{return millis();}
  bool connected() override{return bool(Serial);}
  void idle_ms(uint16_t ms) override{delay(ms);}
  void safe() override{
    uart_close();spi_close();
    for(uint8_t i=0;i<30;i++)if(allowed(i))floating(i);
  }
  void gpio_mode(uint8_t pin,uint8_t mode) override{
    floating(pin);
    if(mode){gpio_put(pin,mode==2);gpio_set_dir(pin,GPIO_OUT);}
  }
  uint8_t gpio_read(uint8_t pin) override{return ::gpio_get(pin)?1:0;}
  bool uart_open(uint32_t baud) override{
    uart_init(uart0,baud);uart_set_format(uart0,8,1,UART_PARITY_NONE);
    uart_set_hw_flow(uart0,false,false);uart_set_fifo_enabled(uart0,true);
    gpio_set_function(0,GPIO_FUNC_UART);gpio_set_function(1,GPIO_FUNC_UART);
    u=true;head=0;tail=0;dropped=0;active=this;
    irq_set_exclusive_handler(UART0_IRQ,irq_rx);irq_set_enabled(UART0_IRQ,true);
    uart_set_irq_enables(uart0,true,false);return true;
  }
  void uart_close() override{
    if(u){uart_set_irq_enables(uart0,false,false);irq_set_enabled(UART0_IRQ,false);
      irq_remove_handler(UART0_IRQ,irq_rx);active=nullptr;uart_deinit(uart0);}
    u=false;floating(0);floating(1);head=0;tail=0;
  }
  size_t uart_tx(const uint8_t* p,size_t n) override{
    if(!u)return 0;
    size_t i=0;while(i<n && uart_is_writable(uart0))uart_putc_raw(uart0,p[i++]);
    return i;
  }
  void drain(){
    for(unsigned i=0;i<256 && uart_is_readable(uart0);i++){
      uint32_t raw=uart_get_hw(uart0)->dr;
      size_t next=(head+1)%N;
      if((raw&0xf00) || next==tail){if(dropped!=UINT32_MAX)dropped=dropped+1;}
      else{rx[head]=uint8_t(raw);head=next;}
    }
  }
  void service() override{}
  size_t uart_rx(uint8_t* p,size_t n) override{
    uint32_t irq=save_and_disable_interrupts();size_t i=0;
    while(i<n && tail!=head){p[i++]=rx[tail];tail=(tail+1)%N;}
    restore_interrupts(irq);return i;
  }
  uint32_t uart_dropped() override{return dropped;}
  // CEN is open-drain: external pull-up to verified target I/O voltage.
  void cen(bool low){floating(20);if(low){gpio_put(20,0);gpio_set_dir(20,GPIO_OUT);}}
  uint8_t xfer(uint8_t b){uint8_t r=0;spi_write_read_blocking(spi0,&b,&r,1);return r;}
  bool bk_uart_link(bool reset_target,uint16_t timeout) override{
    const uint8_t req[]={1,0xe0,0xfc,1,0};
    const uint8_t ack[]={4,0x0e,5,1,0xe0,0xfc,1,0};
    if(reset_target){cen(true);delay(120);}
    if(!connected()){cen(false);return false;}
    if(!uart_open(115200)){cen(false);return false;}
    cen(false);
    uint32_t start=millis(),next=start;size_t matched=0;
    while(uint32_t(millis()-start)<timeout && connected()){
      if(int32_t(millis()-next)>=0){uart_tx(req,sizeof(req));next=millis()+12;}
      uint8_t buf[64];size_t n=uart_rx(buf,sizeof(buf));
      for(size_t i=0;i<n;i++){
        if(buf[i]==ack[matched]){if(++matched==sizeof(ack))return true;}
        else matched=buf[i]==ack[0]?1:0;
      }
      delay(1);
    }
    return false;
  }
  bool bk_spi_enter(uint8_t* id) override{
    if(!spi_open(40000))return false;
    cen(true);delay(120);cen(false);
    gpio_put(17,0);delay(6);
    const uint8_t response=xfer(0xd2);xfer(0xd2);
    gpio_put(17,1);delay(2);
    if(response!=0xd2 || !connected())return false;
    gpio_put(17,0);xfer(0);xfer(0);
    bool ready=false;uint32_t start=millis();
    while(uint32_t(millis()-start)<100 && connected()){
      uint8_t v=xfer(0x9f);if(v!=0 && v!=0xd2){ready=true;break;}
    }
    gpio_put(17,1);if(!ready)return false;
    uint8_t second[3];
    if(!spi_read(0x9f,0,id,3) || !spi_read(0x9f,0,second,3))return false;
    return !memcmp(id,second,3) && id[0]!=0 && id[0]!=0xff &&
      id[2]>=0x10 && id[2]<=0x18;
  }
  // JL USB_KEY: D+ clock GP8, D- data GP9; direction-only open drain.
  // External pullups and isolated USB path required; no target USB host here.
  int jl_key(uint16_t timeout) override{
    PIO pio=pio0;
    const uint16_t ins[]={
      pio_encode_pull(false,true),pio_encode_set(pio_x,15),
      pio_encode_out(pio_pindirs,2),pio_encode_jmp_x_dec(2),
      pio_encode_pull(false,true),pio_encode_set(pio_x,15),
      pio_encode_out(pio_pindirs,2),pio_encode_jmp_x_dec(6),
      pio_encode_set(pio_pindirs,0),pio_encode_irq_set(true,0)
    };
    struct pio_program prog{};prog.instructions=ins;prog.length=10;prog.origin=-1;
    if(!pio_can_add_program(pio,&prog))return -1;
    int sm=pio_claim_unused_sm(pio,false);if(sm<0)return -1;
    uint offset=pio_add_program(pio,&prog);
    for(uint pin=8;pin<=9;pin++){floating(pin);pio_gpio_init(pio,pin);}
    pio_sm_config c=pio_get_default_sm_config();
    sm_config_set_out_pins(&c,8,2);sm_config_set_set_pins(&c,8,2);
    sm_config_set_out_shift(&c,true,false,32);sm_config_set_wrap(&c,offset,offset+9);
    sm_config_set_clkdiv(&c,float(clock_get_hz(clk_sys))/200000.0f);
    pio_sm_init(pio,sm,offset,&c);
    pio_sm_set_pins_with_mask(pio,sm,0,3u<<8);
    pio_sm_set_consecutive_pindirs(pio,sm,8,2,false);
    uint32_t words[2]={0,0};
    for(unsigned bit=0;bit<16;bit++){
      unsigned data=(0x16ef & (1u<<(15-bit)))?0:2;
      for(unsigned phase=0;phase<2;phase++){
        unsigned slot=bit*2+phase;
        words[slot/16]|=(data|(phase==0?1:0))<<((slot%16)*2);
      }
    }
    pio_interrupt_clear(pio,sm);pio_sm_set_enabled(pio,sm,true);
    uint32_t start=millis();int result=0;bool seen_high=false;
    while(uint32_t(millis()-start)<timeout && connected()){
      if(gpio_get(8)&&gpio_get(9))seen_high=true;
      pio_sm_put_blocking(pio,sm,words[0]);pio_sm_put_blocking(pio,sm,words[1]);
      uint32_t frame=micros();
      while(!pio_interrupt_get(pio,sm) && uint32_t(micros()-frame)<3000){}
      if(!pio_interrupt_get(pio,sm)){result=-1;break;}
      pio_interrupt_clear(pio,sm);
      uint32_t window=micros(),low=window;
      while(uint32_t(micros()-window)<2500){
        if(gpio_get(8)||gpio_get(9))low=micros();
        else if(seen_high && uint32_t(micros()-low)>=600){result=1;break;}
      }
      if(result)break;
    }
    pio_sm_set_enabled(pio,sm,false);pio_interrupt_clear(pio,sm);
    pio_sm_clear_fifos(pio,sm);pio_sm_unclaim(pio,sm);pio_remove_program(pio,&prog,offset);
    floating(8);floating(9);return result;
  }
  bool spi_open(uint32_t hz) override{
    // Hold chip select high before enabling clock/data alternate functions.
    floating(17);gpio_put(17,1);gpio_set_dir(17,GPIO_OUT);
    spi_init(spi0,hz);spi_set_format(spi0,8,SPI_CPOL_0,SPI_CPHA_0,SPI_MSB_FIRST);
    gpio_set_function(16,GPIO_FUNC_SPI);gpio_set_function(18,GPIO_FUNC_SPI);gpio_set_function(19,GPIO_FUNC_SPI);
    s=true;return true;
  }
  void spi_close() override{
    if(s){gpio_put(17,1);spi_deinit(spi0);}
    s=false;for(uint8_t i=16;i<=19;i++)floating(i);
  }
  bool spi_read(uint8_t cmd,uint32_t addr,uint8_t* dst,size_t len) override{
    if(!s || (cmd!=0x9f && cmd!=0x03 && cmd!=0x5a))return false;
    uint8_t prefix[5]={cmd,uint8_t(addr>>16),uint8_t(addr>>8),uint8_t(addr),0};
    size_t header=cmd==0x9f?1:cmd==0x5a?5:4;
    gpio_put(17,0);
    int w=spi_write_blocking(spi0,prefix,header);
    int r=spi_read_blocking(spi0,0xff,dst,len);
    gpio_put(17,1);
    return w==int(header) && r==int(len);
  }
};

PicoHal* PicoHal::active=nullptr;
PicoHal hal;
Controller ctrl(hal);
Decoder decoder;
Frame request,response;
uint8_t tx[WIRE_CAP];
size_t txLen=0,txPos=0;

void setup(){
  ctrl.reset();
  Serial.begin(115200);
}
void loop(){
  ctrl.tick();
  if(!hal.connected()){
    decoder.reset();txLen=txPos=0;delay(1);return;
  }
  if(txPos<txLen){
    int available=Serial.availableForWrite();
    if(available>0){
      size_t chunk=txLen-txPos;
      if(chunk>size_t(available))chunk=size_t(available);
      txPos+=Serial.write(tx+txPos,chunk);
    }
    return;
  }
  for(unsigned i=0;i<256 && Serial.available();i++){
    int c=Serial.read();
    if(c>=0 && decoder.feed(uint8_t(c),request)){
      ctrl.handle(request,response);
      txLen=pack(response,tx,sizeof(tx));txPos=0;
      break;
    }
  }
}
