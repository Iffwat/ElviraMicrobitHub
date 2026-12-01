"""Phase 6 features in the whole window, against SimTransport on a real qasync loop.

Same pattern as test_gui_live.py: plain tests, one scenario per fresh loop.
"""

import asyncio
import csv
import json

import pytest
import qasync
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from microbithub.core.profile import CardLayout, Profile, save_profile
from microbithub.core.session import SessionState
from microbithub.gui import theme
from microbithub.gui.main_window import MainWindow
from microbithub.input.gamepad import PadState
from microbithub.transport.sim import SimTransport


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def run(qapp):
    loop = qasync.QEventLoop(qapp)
    yield loop.run_until_complete
    pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
    for task in pending:
        task.cancel()
    if pending:
        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
    loop.close()


async def wait_until(cond, timeout=2.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


def make_window(**window_options):
    sims = []

    def factory():
        sim = SimTransport(animate=False)
        sims.append(sim)
        return sim

    window = MainWindow(
        transports={"Simulator": factory},
        session_options={"heartbeat_interval": 0.05, "ack_timeout": 0.15},
        **window_options,
    )
    window.show()
    window.activateWindow()
    return window, sims


async def connect(window, sims):
    window.connection_bar.connect_button.click()
    await wait_until(lambda: window.session is not None and window.session.is_ready)
    return sims[-1]


async def finish(window):
    await window.disconnect_device()
    window.close()


def terminal_has(window, text):
    return any(text in line for line in window.terminal.lines())


def press(window, key):
    QTest.keyPress(window.grid, key)


def release(window, key):
    QTest.keyRelease(window.grid, key)


def test_wasd_drives_the_motors_and_letting_go_stops(run):
    async def scenario():
        window, sims = make_window()
        sim = await connect(window, sims)
        assert "M1 (left) + M2 (right)" in window.drive_label.text()
        speed = window.grid.drive.speed / 100

        press(window, Qt.Key.Key_W)
        top = round(255 * speed)
        await wait_until(lambda: sim.cards["M1"].value == top and sim.cards["M2"].value == top)
        assert window.card_widget("M1").slider.value() == top  # the card shows it too
        assert "Driving (WASD)" in window.drive_label.text()

        release(window, Qt.Key.Key_W)
        await wait_until(lambda: sim.cards["M1"].value == 0 and sim.cards["M2"].value == 0)

        press(window, Qt.Key.Key_D)  # spin right
        await wait_until(lambda: sim.cards["M1"].value > 0 > sim.cards["M2"].value)
        release(window, Qt.Key.Key_D)
        await wait_until(lambda: sim.cards["M1"].value == 0 and sim.cards["M2"].value == 0)
        await finish(window)

    run(scenario())


def test_typing_in_a_text_box_does_not_drive(run):
    async def scenario():
        window, sims = make_window()
        sim = await connect(window, sims)
        edit = window.card_widget("T2").edit
        edit.setFocus()
        QTest.keyClicks(edit, "wasd")
        assert edit.text() == "wasd"
        await asyncio.sleep(0.1)
        assert sim.cards["M1"].value == 0 and not window.drive.active
        await finish(window)

    run(scenario())


def test_window_losing_focus_stops_driving(run, qapp):
    async def scenario():
        window, sims = make_window()
        sim = await connect(window, sims)
        press(window, Qt.Key.Key_W)
        await wait_until(lambda: sim.cards["M1"].value > 0)
        # The key release goes to another app: we only see the deactivation.
        from PySide6.QtCore import QEvent

        qapp.sendEvent(qapp, QEvent(QEvent.Type.ApplicationDeactivate))
        await wait_until(lambda: sim.cards["M1"].value == 0 and sim.cards["M2"].value == 0)
        await finish(window)

    run(scenario())


def test_edit_mode_stops_and_blocks_driving(run):
    async def scenario():
        window, sims = make_window()
        sim = await connect(window, sims)
        press(window, Qt.Key.Key_W)
        await wait_until(lambda: sim.cards["M1"].value > 0)
        window.edit_action.trigger()  # Ctrl+E
        assert window.edit_banner.isVisible() and window.grid.editing
        await wait_until(lambda: sim.cards["M1"].value == 0)
        release(window, Qt.Key.Key_W)
        press(window, Qt.Key.Key_W)
        await asyncio.sleep(0.1)
        assert sim.cards["M1"].value == 0
        release(window, Qt.Key.Key_W)
        window.set_editing(False)
        await finish(window)

    run(scenario())


def test_inverted_motor_from_a_profile(run, tmp_path):
    async def scenario():
        window, sims = make_window()
        path = save_profile(
            Profile(cards=[CardLayout(id="M1", invert=True, title="Left (reversed)")]),
            tmp_path / "rev",
        )
        assert window.open_profile(path)
        sim = await connect(window, sims)
        assert window.card_widget("M1").title() == "Left (reversed) (M1)"

        press(window, Qt.Key.Key_W)
        await wait_until(lambda: sim.cards["M2"].value > 0)
        await wait_until(lambda: sim.cards["M1"].value == -sim.cards["M2"].value)
        # The card shows "forwards" although the device turns backwards.
        assert window.card_widget("M1").slider.value() > 0
        release(window, Qt.Key.Key_W)
        await wait_until(lambda: sim.cards["M1"].value == 0)
        await finish(window)

    run(scenario())


def test_save_and_open_layout(run, tmp_path, monkeypatch):
    async def scenario():
        window, sims = make_window()
        await connect(window, sims)
        window.grid.move_card("A1", "M1")
        window.grid.rename_card("M2", "Right")
        window.set_drive_option(speed=40)
        path = window.save_profile(tmp_path / "class")
        assert path.name == "class.mhub.json" and window.windowTitle() == "MicrobitHub — class"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["cards"][0]["id"] == "A1" and data["drive"] == {"speed": 40}

        window.grid.reset_layout()
        assert window.grid.display_order()[0] == "M1"
        assert window.open_profile(path)
        assert window.grid.display_order()[0] == "A1"
        assert window.card_widget("M2").title() == "Right (M2)"
        assert window.grid.drive.speed == 40

        bad = tmp_path / "bad.mhub.json"
        bad.write_text('{"format": "microbithub-profile", "cards": [{"id": "M1", "rows": 9}]}')
        warnings = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a))
        assert not window.open_profile(bad)
        assert warnings and terminal_has(window, "rows")
        assert window.grid.display_order()[0] == "A1"  # nothing half-applied
        await finish(window)

    run(scenario())


def test_csv_log(run, tmp_path):
    async def scenario():
        window, sims = make_window()
        sim = await connect(window, sims)
        assert window.start_csv_log(tmp_path / "data.csv")
        assert "CSV" in window.record_label.text()
        sim.set_sensor("A1", 640)
        await wait_until(lambda: window.grid.cards["A1"].value == 640)
        window.card_widget("M1").set_from_user(120)
        await wait_until(lambda: sim.cards["M1"].value == 120)
        window.stop_csv_log()
        with (tmp_path / "data.csv").open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        assert {r["card"] for r in rows} >= {"M1", "A1", "T1"}  # starts with every value
        assert any(r["card"] == "A1" and r["value"] == "640" for r in rows)
        assert any(r["card"] == "M1" and r["value"] == "120" for r in rows)
        assert terminal_has(window, "CSV log saved")
        await finish(window)

    run(scenario())


def test_record_then_replay(run, tmp_path):
    async def scenario():
        window, sims = make_window()
        sim = await connect(window, sims)
        assert window.start_recording(tmp_path / "lesson")
        assert "REC" in window.record_label.text()
        sim.set_sensor("A1", 300)
        await wait_until(lambda: window.grid.cards["A1"].value == 300)
        window.card_widget("M1").set_from_user(-90)
        await wait_until(lambda: sim.cards["M1"].value == -90)
        sim.set_sensor("A1", 800)
        await wait_until(lambda: window.grid.cards["A1"].value == 800)
        window.stop_recording()
        await window.disconnect_device()
        assert window.session.state is SessionState.DISCONNECTED

        assert window.start_replay(tmp_path / "lesson.mhubrec", speed=4.0)
        await wait_until(lambda: window.session.is_ready)
        assert window.replaying and "REPLAY" in window.record_label.text()
        assert not window.card_widget("M1").slider.isEnabled()  # locked
        assert not window.record_action.isEnabled()
        assert not window.drive.enabled
        await wait_until(lambda: terminal_has(window, "Replay finished"))
        assert window.grid.cards["A1"].value == 800
        assert window.grid.cards["M1"].value == -90

        await window.disconnect_device()
        assert not window.replaying
        assert not window.grid.read_only
        window.close()

    run(scenario())


def test_replay_refused_while_connected_and_for_bad_files(run, tmp_path):
    async def scenario():
        window, sims = make_window()
        bad = tmp_path / "x.mhubrec"
        bad.write_text("hello", encoding="utf-8")
        assert not window.start_replay(bad)
        assert terminal_has(window, "Could not replay")
        await connect(window, sims)
        assert not window.start_replay(bad)
        assert terminal_has(window, "Disconnect first")
        await finish(window)

    run(scenario())


def test_recording_needs_a_connection(run, tmp_path):
    async def scenario():
        window, _ = make_window()
        assert not window.start_recording(tmp_path / "r")
        assert terminal_has(window, "Connect to a micro:bit before recording")
        window.close()

    run(scenario())


def test_settings_remember_theme_and_layout(run, tmp_path, qapp):
    async def scenario():
        settings = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
        window, sims = make_window(settings=settings)
        await connect(window, sims)
        window.set_theme("dark")
        assert theme.is_dark(qapp.palette())
        window.grid.set_hidden("T1", True)
        await finish(window)
        await wait_until(lambda: not window.isVisible())

        theme.apply_theme("system")
        again, sims2 = make_window(
            settings=QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
        )
        assert theme.current_theme() == "dark"
        assert again.theme_actions["dark"].isChecked()
        await connect(again, sims2)
        assert again.card_widget("T1").isHidden()
        again.set_theme("light")
        assert not theme.is_dark(qapp.palette())
        await finish(again)
        theme.apply_theme("system")

    run(scenario())


class FakePad:
    def __init__(self):
        self.state = PadState("Test pad")

    def poll(self):
        return self.state

    def close(self):
        pass


def test_gamepad_drives_and_its_button_is_an_estop(run):
    async def scenario():
        pad = FakePad()
        window, sims = make_window(gamepad_backend=pad)
        sim = await connect(window, sims)
        await wait_until(lambda: window.gamepad_label.text() == "🎮 Test pad")

        pad.state = PadState("Test pad", 0.0, 1.0)
        await wait_until(lambda: sim.cards["M1"].value > 0 and sim.cards["M2"].value > 0)
        pad.state = PadState("Test pad", 0.0, 0.0)
        await wait_until(lambda: sim.cards["M1"].value == 0 and sim.cards["M2"].value == 0)

        pad.state = PadState("Test pad", 0.0, 1.0)
        await wait_until(lambda: sim.cards["M1"].value > 0)
        pad.state = PadState("Test pad", 0.0, 1.0, frozenset({1}))  # B: emergency stop
        await wait_until(lambda: sim.estopped)
        await wait_until(lambda: sim.cards["M1"].value == 0)
        assert window.connection_bar.estopped

        pad.state = None  # unplugged
        await wait_until(lambda: window.gamepad_label.text() == "")
        assert terminal_has(window, "Gamepad disconnected")
        await finish(window)

    run(scenario())


def test_drive_menu_lists_targets_and_speeds(run):
    async def scenario():
        window, sims = make_window()
        await connect(window, sims)
        window._fill_drive_menu()
        texts = []
        for act in window.drive_menu.actions():
            texts.append(act.text())
            if act.menu():
                texts += [a.text() for a in act.menu().actions()]
        assert "Motors M2 (left) + M1 (right)" in texts
        assert "100 %" in texts and "&Keyboard (W A S D)" in texts
        window.set_drive_option(target="motors", left="M2", right="M1")
        assert window.drive.target.cards == ("M2", "M1")
        window.set_drive_option(target="off")
        assert window.drive.target is None and window.drive_label.text() == ""
        await finish(window)

    run(scenario())
