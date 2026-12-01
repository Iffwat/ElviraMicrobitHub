// =====================================================================
//  MicrobitHub basic example: the micro:bit on the dashboard, no wiring
//
//  "start MicrobitHub" alone is enough. Because this program adds no
//  cards of its own, the dashboard shows the micro:bit itself:
//    A, B, LOGO          buttons A and B and the touch logo (lights)
//    P0, P1, P2          the big pins, analog 0..1023
//    TEMP, LIGHT         temperature (°C) and light level
//    ACC_X/ACC_Y/ACC_Z   tilt in mg
//    LEDS                type a message -> it scrolls on the LEDs
//
//  Want these AND your own cards? Use "add basic micro:bit cards" first,
//  then your "add ... card" blocks, then "start MicrobitHub". Example:
//
//    microbithub.addBasicCards()
//    microbithub.addOutput(HubOutputKind.Digital, "D1", HubPin.P12, "Lamp")
//    microbithub.start()
// =====================================================================

microbithub.start()
