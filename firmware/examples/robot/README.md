# MicrobitHub example robot

A complete, commented robot program for a **micro:bit V2 + Cytron Motion:bit**,
controlled from the MicrobitHub dashboard. It uses every kind of card: two motors,
a servo, analog and digital inputs, an output and a hold button, text both ways, the
built-in temperature sensor, a gauge and a sound card.

## Open it in MakeCode

1. <https://makecode.microbit.org> → **New Project**.
2. **JavaScript** (top) → **Explorer** (under the simulator) → **pxt.json** →
   **Edit Settings As text**, and make `"dependencies"` exactly:

   ```json
   "dependencies": {
       "core": "*",
       "bluetooth": "*",
       "microbithub": "github:Iffwat/ElviraMicrobitHub/firmware/makecode#phase6"
   },
   ```

   (No `"radio"`: radio and Bluetooth can't be used together.)
3. Open **main.ts** in the Explorer, replace everything with
   [`main.ts`](main.ts) from this folder, then switch to **Blocks**. The `//`
   comments become comments on the blocks.
4. Gear icon → **Project Settings** → **No Pairing Required**.
5. **Download** and copy the `.hex` to the micro:bit.

## Try it

1. Run the dashboard: `python -m microbithub`.
2. Pick **Bluetooth** (wait for the scan) or **USB serial**, choose the
   micro:bit, then **Connect**. The 12 cards appear.
3. Drive with **W A S D**; **Space** is the emergency stop.
4. Type in the *Message* card → it scrolls on the micro:bit's LEDs.
5. Hold *Horn* → the micro:bit beeps. Press the bumper while driving forwards →
   the robot stops itself and the PC plays a chime.
6. Rewire without reflashing: **Ctrl+E** → right-click a card → **Wiring**.
   Save the layout with **Ctrl+S**; it is sent to the robot on every connect.

Once phase 6 is merged into `main`, the dependency can be written without
`#phase6`.
