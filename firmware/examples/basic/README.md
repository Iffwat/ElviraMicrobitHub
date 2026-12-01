# MicrobitHub basic example

The smallest MicrobitHub program: just **start MicrobitHub**. With no cards of
its own, it shows the micro:bit itself on the dashboard: buttons A and B, the
touch logo, pins P0 to P2, temperature, light level, tilt (X / Y / Z) and a text
box that scrolls on the LEDs. Nothing needs to be wired.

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

3. Open **main.ts**, replace everything with [`main.ts`](main.ts), then switch
   to **Blocks**: one block, **start MicrobitHub**.
4. Gear icon → **Project Settings** → **No Pairing Required**.
5. **Download** and copy the `.hex` to the micro:bit.

Then run `python -m microbithub`, connect, and press the buttons, tilt the
micro:bit or touch a pin.

To add your own cards as well, put **add basic micro:bit cards** before them
(see the comment in `main.ts`). For a full robot, see [`../robot`](../robot).
