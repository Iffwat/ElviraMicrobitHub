"""Write the PyInstaller version resource for MicrobitHub.exe.

Windows shows it in the exe's Properties -> Details (product name, version,
copyright). The version comes from microbithub.__version__, the single source.

    python packaging/version_info.py build/version_info.txt
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from microbithub import __version__  # noqa: E402

TEMPLATE = """\
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={nums},
    prodvers={nums},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'MicrobitHub'),
        StringStruct('FileDescription', 'MicrobitHub - micro:bit robot dashboard'),
        StringStruct('FileVersion', '{version}'),
        StringStruct('InternalName', 'MicrobitHub'),
        StringStruct('LegalCopyright', 'MIT License'),
        StringStruct('OriginalFilename', 'MicrobitHub.exe'),
        StringStruct('ProductName', 'MicrobitHub'),
        StringStruct('ProductVersion', '{version}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def version_numbers(version: str) -> tuple[int, int, int, int]:
    """``"0.7.0-beta.1"`` -> ``(0, 7, 0, 0)``: Windows wants four numbers."""
    m = re.match(r"(\d+)\.(\d+)\.(\d+)", version)
    if not m:
        raise ValueError(f"version {version!r} is not like 1.2.3")
    major, minor, patch = (int(g) for g in m.groups())
    return major, minor, patch, 0


def render(version: str = __version__) -> str:
    return TEMPLATE.format(nums=version_numbers(version), version=version)


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else Path("build/version_info.txt")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(), encoding="utf-8")
    print(f"Wrote {out} (version {__version__})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
