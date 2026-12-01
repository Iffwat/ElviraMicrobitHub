# PyInstaller spec for dist\MicrobitHub.exe (one file, no console).
# Built by packaging/build.ps1, which writes build/version_info.txt first.
#
# The Qt parts MicrobitHub never uses are left out: Quick/QML, PDF and
# opengl32sw.dll, the software OpenGL fallback (charts draw with QPainter).
# QtOpenGL / QtOpenGLWidgets stay: pyqtgraph's curves import them.
# MicrobitHub.exe --check-bundle (run by build.ps1) catches a part left out
# by mistake.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).parent  # noqa: F821 (SPECPATH is set by PyInstaller)

EXCLUDED_MODULES = [
    "pytest",
    "tkinter",
    "pyqtgraph.opengl",  # 3D plots, unused
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
]
# Binaries (DLLs) left out by file name, lower case.
EXCLUDED_BINARIES = (
    "opengl32sw.dll",
    "qt6quick",
    "qt6qml",
    "qt6pdf",
)


def keep(entry) -> bool:
    name = Path(entry[0]).name.lower()
    return not any(name.startswith(x) or name == x for x in EXCLUDED_BINARIES)


a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "run_microbithub.py")],
    pathex=[str(ROOT / "src")],
    datas=collect_data_files("microbithub"),
    excludes=EXCLUDED_MODULES,
    noarchive=False,
)
a.binaries = [b for b in a.binaries if keep(b)]
a.datas = [d for d in a.datas if keep(d)]

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="MicrobitHub",
    console=False,
    upx=False,
    icon=str(ROOT / "src" / "microbithub" / "assets" / "icon.ico"),
    version=str(ROOT / "build" / "version_info.txt"),
)
