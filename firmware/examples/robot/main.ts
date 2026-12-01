// =====================================================================
//  MicrobitHub example robot
//  micro:bit V2 + Cytron Motion:bit, controlled from the MicrobitHub
//  dashboard (python -m microbithub) over Bluetooth or a USB cable.
//
//  How it works in one sentence: every "add ... card" block below makes a
//  card appear on the dashboard; the dashboard then drives the motors,
//  servo and outputs, and shows the sensors, without any more code.
//
//  Safety is built in (you don't have to code it):
//   - the motors stop 1 second after the dashboard goes quiet (watchdog)
//   - the red STOP button / Space key on the dashboard stops all motors
//   - the motors stop at once if Bluetooth disconnects
// =====================================================================


// ---------------------------------------------------------------------
// 1. MOTORS
// The card for Motion:bit port M1 is called "M1" on the dashboard.
// "max speed" limits both directions (the dashboard can't go faster).
//
// Wired differently? You don't need to change this code:
//   dashboard -> Ctrl+E (edit layout) -> right-click "Left wheel"
//   -> Wiring -> pick M3. The card keeps its name "M1", so the blocks
//   in this program (run motor M1 ...) follow it to port M3.
// Motor turning the wrong way? Right-click it -> Invert direction.
// ---------------------------------------------------------------------
microbithub.addMotor(HubMotor.M1, "Left wheel", 200)
microbithub.addMotor(HubMotor.M2, "Right wheel", 200)
// With two motor cards, the dashboard drives them with the W A S D keys
// (or a gamepad): W forwards, S back, A / D turn. Let go and it stops.


// ---------------------------------------------------------------------
// 2. SERVO
// Gripper on servo port S1: starts at 90 degrees, can only move between
// 20 and 160 degrees (enforced here on the micro:bit, whatever the
// dashboard sends), and moves 1 degree every 5 ms so it doesn't snap.
// ---------------------------------------------------------------------
microbithub.addServo(HubServo.S1, "Gripper", 90, 20, 160, 5)


// ---------------------------------------------------------------------
// 3. INPUTS (read 20 times per second, changes are sent automatically)
// Analog input works on P0, P1 and P2 only. The dashboard shows a live
// chart for analog inputs and an LED for digital ones.
// Sensor plugged into another pin? Rewire it from the dashboard
// (edit mode -> right-click -> Wiring) instead of editing this line.
// ---------------------------------------------------------------------
microbithub.addInput(HubInputKind.Analog, "A1", HubPin.P0, "Light sensor")
microbithub.addInput(HubInputKind.Digital, "D1", HubPin.P1, "Bumper")


// ---------------------------------------------------------------------
// 4. OUTPUTS (the dashboard controls them)
// D2: an ON/OFF switch on the dashboard that drives pin P12.
// H1: a "hold" button with no pin: this program decides what it does
//     (see "on card H1 changed" below).
// ---------------------------------------------------------------------
microbithub.addOutput(HubOutputKind.Digital, "D2", HubPin.P12, "Headlight")
microbithub.addOutput(HubOutputKind.Button, "H1", HubPin.None, "Horn")


// ---------------------------------------------------------------------
// 5. TEXT, SENSORS, GAUGE AND SOUND
// T1: text from the micro:bit to the dashboard (a status line).
// T2: a text box on the dashboard; what you type arrives here.
// E1: the micro:bit's own temperature sensor, sent automatically.
// G1: a bar gauge (0..100) that this program fills in itself.
// B1: a sound card: the micro:bit asks the PC to play a sound
//     (siren, chime or beep; they play offline on the PC).
// ---------------------------------------------------------------------
microbithub.addText("T1", HubTextDirection.ToDashboard, "Status")
microbithub.addText("T2", HubTextDirection.FromDashboard, "Message")
microbithub.addSensor("E1", HubSensor.Temperature, "Temperature")
microbithub.addGauge("G1", 0, 100, "Light %")
microbithub.addSound("B1", "Alarm")


// ---------------------------------------------------------------------
// 6. START
// Always last, after all the cards: starts USB serial, Bluetooth, the
// watchdog and sensor streaming. Remember: project settings (gear icon)
// -> "No Pairing Required" for Bluetooth.
// ---------------------------------------------------------------------
microbithub.start()


// =====================================================================
//  EVENTS: things the dashboard does that this program reacts to
// =====================================================================

// The text box (T2): show the message on the LEDs.
microbithub.onTextReceived("T2", function (text) {
    basic.showString(text)
})

// The Horn button (H1): 1 while held on the dashboard, 0 when released.
microbithub.onValueChanged("H1", function (value) {
    if (value == 1) {
        music.ringTone(523)
    } else {
        music.stopAllSounds()
    }
})

// The dashboard's emergency stop (the motors are already off).
microbithub.onEmergencyStop(function () {
    basic.showIcon(IconNames.No)
    microbithub.playSound("B1", HubSound.Siren, HubSoundMode.Once)
    microbithub.log("Emergency stop!")  // appears in the dashboard terminal
})


// =====================================================================
//  MAIN LOOP: the robot's own behaviour
// =====================================================================
let bumperBefore = 0
basic.forever(function () {
    // Status line on the dashboard.
    if (microbithub.isEstopped()) {
        microbithub.setText("T1", "STOPPED - press RESUME")
    } else if (microbithub.isConnected()) {
        microbithub.setText("T1", "Ready - drive with W A S D")
    } else {
        microbithub.setText("T1", "Waiting for the dashboard")
    }

    // Fill the gauge from the light sensor (0..1023 -> 0..100 %).
    microbithub.setValue("G1", pins.map(microbithub.value("A1"), 0, 1023, 0, 100))

    // Bumper just pressed: if the robot drives forwards, stop it and
    // ask the dashboard to play a chime. ("run motor" also moves the
    // motor's slider on the dashboard.)
    let bumper = microbithub.value("D1")
    if (bumper == 1 && bumperBefore == 0) {
        if (microbithub.value("M1") > 0 || microbithub.value("M2") > 0) {
            microbithub.runMotor(HubMotor.M1, 0)
            microbithub.runMotor(HubMotor.M2, 0)
            microbithub.log("Bumper hit: motors stopped")
        }
        microbithub.playSound("B1", HubSound.Chime, HubSoundMode.Once)
    }
    bumperBefore = bumper

    basic.pause(100)
})


// =====================================================================
//  OPTIONAL: drive with a joystick card instead
// =====================================================================
// If your program adds a joystick card, the dashboard's W A S D keys and
// gamepad move the joystick instead of the two motors, and your program
// decides how x / y turn into motor speeds. To try it, remove the //
// in front of these lines:
//
// microbithub.addJoystick("J1", "Drive")      // put this before start()
//
// basic.forever(function () {
//     let x = microbithub.joystickX("J1")    // -100 left .. 100 right
//     let y = microbithub.joystickY("J1")    // -100 back .. 100 forwards
//     microbithub.runMotor(HubMotor.M1, (y + x) * 2)
//     microbithub.runMotor(HubMotor.M2, (y - x) * 2)
//     basic.pause(50)
// })
