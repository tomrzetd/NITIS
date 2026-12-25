// SPDX-License-Identifier: GPL-2.0-only
#include <Arduino.h>
#include "hardware/gpio.h"
#include "hardware/uart.h"
#include "hardware/spi.h"
#include "controller.hpp"

using namespace nitis;
class PicoHal final : public Hal {
  bool u=false,s=false;
  static constexpr size_t N=4096;
  uint8_t rx[N]{};
  size_t head=0,tail=0;
  uint32_t dropped=0;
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
    head=tail=0;dropped=0;u=true;return true;
  }
  void uart_close() override{
    if(u)uart_deinit(uart0);
    u=false;floating(0);floating(1);head=tail=0;
  }
  size_t uart_tx(const uint8_t* p,size_t n) override{
    if(!u)return 0;
    size_t i=0;while(i<n && uart_is_writable(uart0))uart_putc_raw(uart0,p[i++]);
    return i;
  }
  void service() override{
    if(!u)return;
    // Budget avoids starving USB under a continuous target stream.
    for(unsigned i=0;i<256 && uart_is_readable(uart0);i++){
      uint8_t b=uart_getc(uart0);size_t next=(head+1)%N;
      if(next==tail){if(dropped!=UINT32_MAX)++dropped;}
      else{rx[head]=b;head=next;}
    }
  }
  size_t uart_rx(uint8_t* p,size_t n) override{
    service();size_t i=0;
    while(i<n && tail!=head){p[i++]=rx[tail];tail=(tail+1)%N;}return i;
  }
  uint32_t uart_dropped() override{return dropped;}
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
