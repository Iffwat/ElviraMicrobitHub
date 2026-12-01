# Phase 7 — Packaging

**Status:** ✅ Done in software. The exe builds, carries its icon and version info, and
passes the smoke test and bundle check locally; CI builds the installer. Still to do:
install it on a PC without Python, and code signing (see *Not covered yet*).

## Goal

The app runs on a Windows PC without Python installed, with an icon, an installer and
a user guide.

## What a user downloads

From a GitHub Release (tag `vX.Y.Z`, see [cd.md](../cd.md)):

| File | What it is |
|------|-----------|
| `MicrobitHub-vX.Y.Z-setup.exe` | Installer: current user only (**no administrator rights**, which school PCs rarely give), Start-menu shortcut, optional desktop shortcut, uninstall in *Settings → Apps*, starts the app at the end |
| `MicrobitHub-vX.Y.Z-windows-x64.exe` | The same app as one file, no install (e.g. on a USB stick) |
| `*.sha256` | Checksums |

Every pull request and push to `main` also gets both as a dev build artifact.

## What was built

| Piece | Where |
|-------|-------|
| App icon (blue rounded square, a micro:bit "face", wireless arcs), drawn with Qt: no image editor, no Pillow. The `.ico` holds 16–256 px PNG entries | `src/microbithub/devtools/make_icon.py` → `assets/icon.png`, `assets/icon.ico` |
| Icon on the window and taskbar, with an own Windows *AppUserModelID* so `python -m microbithub` doesn't show Python's icon | `src/microbithub/gui/icon.py`, `app.py` |
| Exe version info (*Properties → Details*: product name, version, description) from `__version__` | `packaging/version_info.py` |
| PyInstaller spec: icon, version info, unused Qt parts left out | `packaging/MicrobitHub.spec` |
| Installer | `packaging/installer.iss` (Inno Setup 6) |
| Bundle check: loads sounds, a chart, pygame, bleak and pyserial inside the built exe | `MicrobitHub.exe --check-bundle <file>`, `src/microbithub/devtools/bundle_check.py` |
| Build script: version info → PyInstaller → version check → smoke test → bundle check → installer (`-Installer`). Works in Windows PowerShell 5.1 and PowerShell 7 | `packaging/build.ps1` |
| Help menu: **User guide** (F1), **MakeCode blocks**, links in *About* | `gui/main_window.py` |
| User guide | [docs/user-guide.md](../user-guide.md) |
| MakeCode block reference | [docs/blocks.md](../blocks.md) |

## Size

After phase 6 (pygame, pydantic, Qt Multimedia) the exe had grown to **81.5 MB**. The
spec now leaves out Qt Quick/QML, Qt PDF and `opengl32sw.dll` (the software OpenGL
fallback; the charts draw with QPainter): **66.3 MB**.

QtOpenGL / QtOpenGLWidgets have to stay: pyqtgraph's curve code imports them. The first
slim build left them out, and the window still opened (smoke test passed), but every
chart would have crashed. The bundle check caught it:

```
FAIL chart      ModuleNotFoundError: No module named 'PySide6.QtOpenGL'
```

That is why the bundle check exists: the smoke test only opens the window, while
sounds, charts, the gamepad and Bluetooth are loaded later.

## Results (local build, Windows 11)

```
Built dist\MicrobitHub.exe (66.3 MB, version 0.1.0)
Version info OK (MicrobitHub 0.1.0)
Smoke test passed
OK   assets     3 sounds, icon
OK   icon       sizes [16, 24, 32, 48, 64, 128, 256]
OK   sounds     Qt Multimedia loaded, chime.wav Ready
OK   chart      pyqtgraph 0.14.0
OK   gamepad    pygame 2.6.1, 0 gamepad(s) connected
OK   bluetooth  bleak loaded (WinRT backend)
OK   serial     2 serial port(s)
All parts loaded.
```

Windows Explorer shows the icon on `MicrobitHub.exe`. Inno Setup isn't installed on the
development PC, so the installer is first built by CI (`packaging/install_inno.ps1`
installs it with Chocolatey when the runner image lacks it).

Tests: `tests/test_packaging.py` (icon file and writer, version resource, installer
settings, bundle check pass and failure report, Help links, linked docs exist).

## Not covered yet

- **Code signing.** Without it Windows SmartScreen shows *"Windows protected your PC"*
  on first run (**More info → Run anyway**, explained in the user guide). Signing needs
  a code-signing certificate (bought, or Azure Trusted Signing) stored as a GitHub
  secret, then a `signtool sign` step for both exes in `release.yml`.
- Installing the setup on a clean PC without Python (and uninstalling it).
- A release: bump `__version__` (still `0.1.0`), merge to `main`, push a `v*` tag.
- macOS / Linux packages.

## Done when

The app runs on a Windows PC without Python installed, with an icon and a user guide.
