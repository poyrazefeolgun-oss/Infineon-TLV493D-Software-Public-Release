// Build with build_a1b6.ps1 to expose the frame counter in a local library copy.
// Program the resulting A1B6_Recovery_v1.hex through the XMC1100 debugger.

#include <Wire.h>
#include <Tlv493d.h>
#include <xmc_wdt.h>

Tlv493d tlv;
constexpr uint32_t FRAME_STALL_MS = 100;

// 17-byte binary packet:
// uint32_t timestamp = 4 bytes
// float x            = 4 bytes
// float y            = 4 bytes
// float z            = 4 bytes
// uint8_t footer     = 1 byte
struct __attribute__((__packed__)) DataPacket {
  uint32_t timestamp;
  float x;
  float y;
  float z;
  uint8_t footer;
};

DataPacket packet;

void setup() {
  // Covers a blocked I2C transaction as well as repeated failed reads.
  XMC_WDT_CONFIG_t watchdog = {};
  watchdog.window_upper_bound = 2UL * 32768UL;
  XMC_WDT_Init(&watchdog);
  XMC_WDT_Start();
  // Keep this at 1,000,000 first because your original setup was stable here
  Serial.begin(1000000);

  // Power/control pin used by the Infineon board setup
  pinMode(15, OUTPUT);
  digitalWrite(15, LOW);
  delay(250);
  digitalWrite(15, HIGH);
  delay(100);

  Wire.begin();

  // Stable I2C speed first
  // Once this works, you can try 1000000 later
  tlv.begin();
  Wire.setClock(400000);

  // Higher-resolution mode
  // This is what gave you the ~0.098 mT step size in Serial Monitor
  tlv.setAccessMode(Tlv493d::MASTERCONTROLLEDMODE);

  // Footer byte for Python alignment check
  packet.footer = 0xAF;
}

void loop() {
  static uint8_t lastFrame = 0xFF;
  static uint32_t lastFrameChange = 0;

  if (tlv.updateData() == 0) {
    const uint8_t frame = tlv.getConversionFrameCounter();
    const uint32_t now = millis();
    if (frame != lastFrame) {
      lastFrame = frame;
      lastFrameChange = now;
    } else if (now - lastFrameChange >= FRAME_STALL_MS) {
      // Run the sensor power-cycle in setup and restart the stream timestamp.
      // The existing logger records the timestamp reset in the event log.
      NVIC_SystemReset();
    }

    const uint32_t timestamp = micros();
    // The XMC core can return a slightly older reading at a timer boundary.
    // Suppress it so the logger only sees real resets and normal counter rollover.
    const uint32_t delta = timestamp - packet.timestamp;
    if (delta == 0 || delta >= 0x80000000UL) {
      return;
    }
    packet.timestamp = timestamp;
    packet.x = tlv.getX();
    packet.y = tlv.getY();
    packet.z = tlv.getZ();

    // Send raw binary packet to Python
    if (Serial.write((uint8_t*)&packet, sizeof(packet)) == sizeof(packet)) {
      XMC_WDT_Service();
    }
  }
}
