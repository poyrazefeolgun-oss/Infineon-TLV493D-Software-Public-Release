#pragma once

#include <Arduino.h>
#include <xmc_gpio.h>

// The W2B6 2GO routes SDA to P2.10 and SCL/INT to P2.11.
// Hardware Wire can block while finishing an address-only transfer on this kit.
namespace SoftwareI2C {
constexpr uint8_t SDA = 10;
constexpr uint8_t SCL = 11;
uint8_t delayUs = 10;
uint8_t lastFailure = 0;

bool useInputRelease = false;
inline uint8_t arduinoPin(uint8_t pin) { return pin == SDA ? 11 : 10; }

inline void release(uint8_t pin) {
  if (useInputRelease) {
    pinMode(arduinoPin(pin), INPUT);
    return;
  }
  XMC_GPIO_SetOutputHigh(XMC_GPIO_PORT2, pin);
}

inline void pullLow(uint8_t pin) {
  if (useInputRelease) {
    digitalWrite(arduinoPin(pin), LOW);
    pinMode(arduinoPin(pin), OUTPUT);
    return;
  }
  XMC_GPIO_SetOutputLow(XMC_GPIO_PORT2, pin);
}
inline bool high(uint8_t pin) { return XMC_GPIO_GetInput(XMC_GPIO_PORT2, pin) != 0; }
inline void pace() { delayMicroseconds(delayUs); }

inline void begin() {
  release(SDA);
  release(SCL);
  if (useInputRelease) return;
  XMC_GPIO_SetMode(XMC_GPIO_PORT2, SDA, XMC_GPIO_MODE_OUTPUT_OPEN_DRAIN);
  XMC_GPIO_SetMode(XMC_GPIO_PORT2, SCL, XMC_GPIO_MODE_OUTPUT_OPEN_DRAIN);
}

inline bool raiseClock() {
  release(SCL);
  const uint32_t start = millis();
  while (!high(SCL)) {
    if (millis() - start >= 2) return false;
  }
  pace();
  return true;
}

inline bool start() {
  release(SDA);
  pace();
  if (!raiseClock() || !high(SDA)) return false;
  pullLow(SDA);
  pace();
  pullLow(SCL);
  return true;
}

inline bool stop() {
  pullLow(SCL);
  pullLow(SDA);
  pace();
  const bool clockReleased = raiseClock();
  release(SDA);
  pace();
  return clockReleased && high(SDA);
}

inline bool writeBit(bool value) {
  if (value) release(SDA); else pullLow(SDA);
  pace();
  const bool ok = raiseClock();
  pullLow(SCL);
  return ok;
}

inline bool readBit(bool &value) {
  release(SDA);
  pace();
  const bool ok = raiseClock();
  value = high(SDA);
  pullLow(SCL);
  return ok;
}

inline bool writeByte(uint8_t value, bool &ack) {
  for (uint8_t mask = 0x80; mask; mask >>= 1) {
    if (!writeBit((value & mask) != 0)) return false;
  }
  bool nack;
  if (!readBit(nack)) return false;
  ack = !nack;
  return true;
}

inline bool writeAcknowledged(uint8_t value) {
  bool ack;
  return writeByte(value, ack) && ack;
}

inline bool readByte(uint8_t &value, bool ack) {
  value = 0;
  for (uint8_t i = 0; i < 8; ++i) {
    bool bit;
    if (!readBit(bit)) return false;
    value = (value << 1) | bit;
  }
  return writeBit(!ack);
}

inline bool resetSensor() {
  // Section 2.3 of the W2B6 user manual. These reserved bytes may be NACKed.
  const uint8_t commands[] = {0xFF, 0xFF, 0x00, 0x00};
  for (uint8_t command : commands) {
    bool ack;
    const bool sent = start() && writeByte(command, ack);
    const bool stopped = stop();
    if (!sent || !stopped) return false;
  }
  delayMicroseconds(50);
  return true;
}

inline bool finish(uint8_t failure) {
  const bool stopped = stop();
  lastFailure = failure ? failure : (stopped ? 0 : 6);
  return lastFailure == 0;
}

inline bool write(uint8_t address, const uint8_t *bytes, uint8_t size) {
  if (!start()) return finish(1);
  if (!writeAcknowledged(address)) return finish(2);
  for (uint8_t i = 0; i < size; ++i) {
    if (!writeAcknowledged(bytes[i])) return finish(i == 0 ? 3 : 4);
  }
  return finish(0);
}

inline bool read(uint8_t address, uint8_t firstRegister, uint8_t *bytes, uint8_t size) {
  // In the factory two-byte protocol the register byte follows the read address
  // in the same transaction, with the master still driving SDA for that byte.
  if (!start()) return finish(1);
  if (!writeAcknowledged(address | 1U)) return finish(2);
  if (!writeAcknowledged(firstRegister)) return finish(3);
  for (uint8_t i = 0; i < size; ++i) {
    if (!readByte(bytes[i], i + 1 < size)) return finish(5);
  }
  return finish(0);
}
}
