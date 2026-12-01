# MicrobitHub

[![CI](https://github.com/Iffwat/ElviraMicrobitHub/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Iffwat/ElviraMicrobitHub/actions/workflows/ci.yml)

Python dashboard for controlling and monitoring a micro:bit + Cytron Motion:bit robot
over Bluetooth or USB. Inspired by MakerLink.

**Status:** Phases 0–5 complete: core, simulator, the dashboard GUI, the micro:bit firmware
(`firmware/makecode`), USB serial and Bluetooth. Run the app and pick **Bluetooth** or
**USB serial** (with the firmware on a micro:bit) or **Simulator**, then press **Connect**.

## Quick start

```powershell
cd C:\Users\USER\Microbithub
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

python -m microbithub          # open the GUI (Bluetooth / USB serial / Simulator → Connect)
python -m microbithub --demo   # console demo against the simulated robot
pytest                         # run the test suite
```

## Documentation

See [`docs/`](docs/README.md): the project plan, one page per phase, and [CI/CD](docs/devops.md).
