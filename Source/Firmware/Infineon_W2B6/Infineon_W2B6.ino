// TLE493D-W2B6 2GO, XMC core 4.1.1, PC/debug UART, XENSIV TLx493D library 1.1.2.
#include <Arduino.h>
#include <TLx493D_inc.hpp>
#include <xmc_wdt.h>
#include "SoftwareI2C.h"

constexpr uint8_t POWER_PIN = 15;

constexpr uint8_t W2B6_A0_WRITE_ADDRESS = 0x6A;
constexpr uint8_t DIAG_REGISTER = 0x06;
constexpr uint8_t MOD1_REGISTER = 0x11;
constexpr uint8_t MOD2_REGISTER = 0x13;
constexpr uint8_t TRIGGER_AFTER_DIAG_READ = 0x80;
constexpr uint8_t FRAME_COUNTER_MASK = 0x03;
constexpr uint32_t FRAME_STALL_MS = 100;

TLx493D_t sensor;
uint32_t sequenceNumber = 0;
uint32_t sensorErrors = 0;
uint32_t previousTimestamp = 0;
uint32_t lastFreshFrame = 0;
uint8_t previousFrame = 0xFF;
uint8_t consecutiveErrors = 0;

struct __attribute__((packed)) Frame {
  char magic[4];
  uint8_t version;
  uint8_t kind;
  uint16_t length;
  uint32_t sequence;
  uint32_t timestamp;
  float x, y, z;
  uint32_t errors;
  uint32_t crc;
};
static_assert(sizeof(Frame) == 36, "Packet layout must match acquisition.py");

uint32_t crc32(const uint8_t *data, size_t size) {
  uint32_t crc = 0xFFFFFFFFUL;
  while (size--) {
    crc ^= *data++;
    for (uint8_t i = 0; i < 8; ++i)
      crc = (crc >> 1) ^ ((crc & 1) ? 0xEDB88320UL : 0);
  }
  return crc ^ 0xFFFFFFFFUL;
}

void sendFrame(uint8_t kind, float x = 0, float y = 0, float z = 0) {
  const uint32_t timestamp = micros();
  const uint32_t delta = timestamp - previousTimestamp;
  if (delta == 0 || delta >= 0x80000000UL) return;
  previousTimestamp = timestamp;
  Frame packet = {{'W', '2', 'B', '6'}, 1, kind, sizeof(Frame), sequenceNumber++,
                  timestamp, x, y, z, sensorErrors, 0};
  packet.crc = crc32(reinterpret_cast<const uint8_t *>(&packet), sizeof(packet) - 4);
  Serial.write(reinterpret_cast<const uint8_t *>(&packet), sizeof(packet));
}

uint8_t startSensor() {
  if (!tlx493d_init(&sensor, TLx493D_W2B6_e)) return 2;
  SoftwareI2C::useInputRelease = true;
  SoftwareI2C::begin();
  digitalWrite(POWER_PIN, LOW);
  delay(250);
  digitalWrite(POWER_PIN, HIGH);
  delay(10);
  SoftwareI2C::delayUs = 20;
  if (!SoftwareI2C::resetSensor()) return 1;
  delay(5);
  if (!SoftwareI2C::read(W2B6_A0_WRITE_ADDRESS, 0, sensor.regMap, DIAG_REGISTER + 1)) return 3;
  uint8_t mod2;
  if (!SoftwareI2C::read(W2B6_A0_WRITE_ADDRESS, MOD2_REGISTER, &mod2, 1)) return 4;
  // A0, factory two-byte read, clock stretching enabled, /INT disabled,
  // master-controlled mode. FP makes MOD1 and the MOD2 rate bits odd parity.
  constexpr uint8_t mode = 0x05;
  const uint8_t parity = !__builtin_parity(mode ^ (mod2 & 0xE0));
  const uint8_t settings[] = {MOD1_REGISTER, static_cast<uint8_t>(mode | (parity << 7))};
  if (!SoftwareI2C::write(W2B6_A0_WRITE_ADDRESS, settings, sizeof(settings))) return 5;
  if (!SoftwareI2C::read(W2B6_A0_WRITE_ADDRESS, MOD1_REGISTER, &sensor.regMap[MOD1_REGISTER], 1) ||
      sensor.regMap[MOD1_REGISTER] != settings[1]) return 6;
  // Switch to the hardware open-drain GPIO mode after startup so that repeated
  // pin reconfiguration does not cap the stream below the 200 Hz host mode.
  SoftwareI2C::useInputRelease = false;
  SoftwareI2C::begin();
  SoftwareI2C::delayUs = 5;
  return 0;
}

void setup() {
  Serial.begin(1000000);
  XMC_WDT_CONFIG_t watchdog = {};
  watchdog.window_upper_bound = 2UL * 32768UL;
  XMC_WDT_Init(&watchdog);
  XMC_WDT_Start();

  pinMode(POWER_PIN, OUTPUT);
  const uint8_t failedStage = startSensor();
  if (failedStage) {
    ++sensorErrors;
    while (true) {
      sendFrame(2, 1, 0, 100 * failedStage + SoftwareI2C::lastFailure);
      delay(200);
    }
  }
  lastFreshFrame = millis();
}

void loop() {
  // Read a complete frame, then trigger the next conversion after register 0x06.
  delayMicroseconds(300);
  uint8_t error = 0;
  if (!SoftwareI2C::read(W2B6_A0_WRITE_ADDRESS, TRIGGER_AFTER_DIAG_READ,
                         sensor.regMap, DIAG_REGISTER + 1)) {
    error = 3;
  } else if (!sensor.functions->hasValidFuseParity(&sensor)) {
    error = 5;
  } else if (!sensor.functions->hasValidData(&sensor)) {
    error = 4;
  } else {
    const uint8_t frame = sensor.regMap[DIAG_REGISTER] & FRAME_COUNTER_MASK;
    if (frame != previousFrame) {
      previousFrame = frame;
      lastFreshFrame = millis();
      double x, y, z;
      sensor.functions->calculateMagneticField(&sensor, &x, &y, &z);
      sendFrame(1, x, y, z);
      consecutiveErrors = 0;
      XMC_WDT_Service();
    }
  }

  if (error) {
    ++sensorErrors;
    if (++consecutiveErrors == 10) {
      sendFrame(2, error, 0, 100 * SoftwareI2C::lastFailure + sensor.regMap[DIAG_REGISTER]);
    }
  }
  if (millis() - lastFreshFrame >= FRAME_STALL_MS) {
    if (!error) sendFrame(2, 4, 0, 1);
    Serial.flush();
    NVIC_SystemReset();
  }
}
