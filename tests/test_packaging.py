"""Phase 7: app icon, exe version info, bundle check and Help links."""

import importlib.util
import os
import struct
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from microbithub import __version__  # noqa: E402
from microbithub.devtools import bundle_check, make_icon  # noqa: E402
from microbithub.gui import icon  # noqa: E402
from microbithub.gui.main_window import (  # noqa: E402
    BLOCKS_URL,
    REPO_URL,
    USER_GUIDE_URL,
    MainWindow,
)

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def load_version_info():
    spec = importlib.util.spec_from_file_location(
        "version_info", ROOT / "packaging" / "version_info.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ico_sizes(data: bytes) -> list[int]:
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind) == (0, 1)
    sizes = []
    for i in range(count):
        width = data[6 + 16 * i]
        size, offset = struct.unpack_from("<II", data, 6 + 16 * i + 8)
        assert data[offset : offset + 8] == b"\x89PNG\r\n\x1a\n"
        assert offset + size <= len(data)
        sizes.append(width or 256)
    return sizes


# ------------------------------------------------------------------ icon


def test_committed_icon_has_every_size():
    data = (icon.ASSETS_DIR / "icon.ico").read_bytes()
    assert ico_sizes(data) == list(make_icon.ICO_SIZES)
    assert (icon.ASSETS_DIR / "icon.png").read_bytes()[:4] == b"\x89PNG"


def test_ico_writer_round_trip(qapp):
    pngs = {s: make_icon.png_bytes(make_icon.render(s)) for s in (16, 256)}
    assert ico_sizes(make_icon.ico_bytes(pngs)) == [16, 256]


def test_render_draws_the_board(qapp):
    image = make_icon.render(64)
    assert image.width() == image.height() == 64
    assert image.pixelColor(0, 0).alpha() == 0  # transparent corner
    assert image.pixelColor(32, 40).name() == "#ffffff"  # the white board


def test_app_icon_loads(qapp):
    qicon = icon.app_icon()
    assert not qicon.isNull()
    assert {16, 256} <= {s.width() for s in qicon.availableSizes()}


def test_windows_app_id_never_raises():
    icon.set_windows_app_id()


# ------------------------------------------------------------ version info


def test_version_numbers():
    vi = load_version_info()
    assert vi.version_numbers("1.2.3") == (1, 2, 3, 0)
    assert vi.version_numbers("0.7.0-beta.1") == (0, 7, 0, 0)
    with pytest.raises(ValueError):
        vi.version_numbers("dev")


def test_version_resource_uses_package_version(tmp_path):
    vi = load_version_info()
    text = vi.render()
    assert f"StringStruct('ProductVersion', '{__version__}')" in text
    assert f"filevers={vi.version_numbers(__version__)}" in text
    out = tmp_path / "v.txt"
    assert vi.main(["version_info.py", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == text


def test_installer_script_matches_build():
    iss = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in iss  # no admin rights needed
    assert "OutputBaseFilename=MicrobitHub-Setup-{#AppVersion}" in iss
    assert f'AppUserModelID: "{icon.APP_USER_MODEL_ID}"' in iss  # taskbar icon matches


# ------------------------------------------------------------ bundle check


def test_bundle_check_passes_from_source(qapp):
    results = {r.name: r for r in bundle_check.run_checks()}
    assert set(results) == {name for name, _ in bundle_check.CHECKS}
    required = {"assets", "icon", "chart", "serial", "bluetooth"}
    if sys.platform == "win32":  # sound and SDL libraries always exist there
        required |= {"sounds", "gamepad"}
    failed = {n: results[n].detail for n in required if not results[n].ok}
    assert not failed


def test_bundle_check_reports_failures(monkeypatch, tmp_path, qapp):
    def broken() -> str:
        raise ImportError("No module named 'PySide6.QtOpenGL'")

    monkeypatch.setattr(bundle_check, "CHECKS", [("chart", broken), ("ok", lambda: "fine")])
    out = tmp_path / "report.txt"
    assert bundle_check.main(str(out)) == 1
    text = out.read_text(encoding="utf-8")
    assert "FAIL chart" in text and "PySide6.QtOpenGL" in text
    assert "OK   ok" in text and "1 check(s) failed." in text


# ------------------------------------------------------------- help menu


def test_help_menu_links(qapp, monkeypatch):
    opened = []
    monkeypatch.setattr(
        "microbithub.gui.main_window.QDesktopServices.openUrl",
        lambda url: opened.append(url.toString()) or True,
    )
    window = MainWindow()
    help_menu = next(
        a.menu() for a in window.menuBar().actions() if a.text().replace("&", "") == "Help"
    )
    actions = {a.text().replace("&", ""): a for a in help_menu.actions() if a.text()}
    assert actions["User guide"].shortcut().toString() == "F1"
    actions["User guide"].trigger()
    actions["MakeCode blocks"].trigger()
    assert opened == [USER_GUIDE_URL, BLOCKS_URL]
    assert all(url.startswith(REPO_URL) for url in opened)
    window.close()


def test_help_link_falls_back_to_terminal(qapp, monkeypatch):
    monkeypatch.setattr("microbithub.gui.main_window.QDesktopServices.openUrl", lambda url: False)
    window = MainWindow()
    window._open_url(USER_GUIDE_URL)
    assert any(USER_GUIDE_URL in line for line in window.terminal.lines())
    window.close()


def test_docs_linked_from_help_exist():
    for url in (USER_GUIDE_URL, BLOCKS_URL):
        path = url.split("/blob/main/", 1)[1]
        assert (ROOT / path).exists(), path
