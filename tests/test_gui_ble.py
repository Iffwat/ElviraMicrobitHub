"""The window's Bluetooth path (background scan) and auto-reconnect."""

import asyncio

import pytest
import qasync
from PySide6.QtWidgets import QApplication

from ble_fakes import FakeBleakClient
from microbithub.core.session import SessionState
from microbithub.gui.main_window import BLUETOOTH, MainWindow
from microbithub.transport.ble import BleTransport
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


async def wait_until(cond, timeout=3.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


def log_text(window):
    return window.terminal.view.toPlainText()


class BleRig:
    def __init__(self, devices, scan_time=0.1):
        self.devices = devices
        self.scan_time = scan_time
        self.scans = 0
        self.clients: list[FakeBleakClient] = []

    async def scan(self):
        self.scans += 1
        await asyncio.sleep(self.scan_time)
        return list(self.devices)

    def factory(self, address):
        def client(addr, **kwargs):
            c = FakeBleakClient(addr, **kwargs)
            self.clients.append(c)
            return c

        return BleTransport(address, client_factory=client)

    def window(self, **options):
        w = MainWindow(
            transports={"Simulator": lambda: SimTransport(animate=False), BLUETOOTH: self.factory},
            device_listers={BLUETOOTH: self.scan},
            session_options={"heartbeat_interval": 0.05, "ack_timeout": 0.15},
            reconnect_delay=0.1,
            **options,
        )
        w.show()
        return w


def test_bluetooth_scan_runs_in_the_background(qapp, run):
    rig = BleRig([("micro:bit [zituz]  (-47 dBm)", "D1:AC:67:A7:51:48")])

    async def scenario():
        window = rig.window()
        bar = window.connection_bar
        bar.transport_box.setCurrentText(BLUETOOTH)
        assert bar.device_box.currentText() == "Scanning…"
        assert not bar.connect_button.isEnabled() and not bar.refresh_button.isEnabled()
        await wait_until(lambda: not bar.scanning)
        assert bar.device_box.currentText() == "micro:bit [zituz]  (-47 dBm)"
        assert bar.connect_button.isEnabled()

        bar.connect_button.click()
        await wait_until(lambda: window.session is not None and window.session.is_ready)
        assert rig.clients[0].address == "D1:AC:67:A7:51:48"
        assert "M1" in window.grid.widgets
        bar.connect_button.click()
        await wait_until(lambda: "disconnect" in rig.clients[0].calls)
        assert rig.clients[0].calls[-2:] == ["stop_notify", "disconnect"]
        window.close()

    run(scenario())


def test_scan_finding_nothing(qapp, run):
    rig = BleRig([])

    async def scenario():
        window = rig.window()
        bar = window.connection_bar
        bar.transport_box.setCurrentText(BLUETOOTH)
        await wait_until(lambda: not bar.scanning)
        assert bar.device_box.currentText() == "No micro:bit found"
        assert not bar.connect_button.isEnabled()
        assert "No micro:bit found over Bluetooth" in log_text(window)
        window.close()

    run(scenario())


def test_reconnects_after_the_radio_link_drops(qapp, run):
    rig = BleRig([("micro:bit [zituz]", "AA:BB")])

    async def scenario():
        window = rig.window()
        bar = window.connection_bar
        bar.transport_box.setCurrentText(BLUETOOTH)
        await wait_until(lambda: not bar.scanning)
        bar.connect_button.click()
        await wait_until(lambda: window.session is not None and window.session.is_ready)
        first = window.session

        rig.clients[0].drop()  # robot out of range / switched off
        await wait_until(lambda: first.state is SessionState.DISCONNECTED)
        await wait_until(lambda: window.session is not first and window.session.is_ready)
        assert len(rig.clients) == 2
        text = log_text(window)
        assert "Connection lost" in text and "Reconnected" in text
        assert bar.connect_button.text() == "Disconnect"
        window.close()

    run(scenario())


def make_sim_window(**options):
    sims = []

    def factory():
        sim = SimTransport(animate=False)
        sims.append(sim)
        return sim

    window = MainWindow(
        transports={"Simulator": factory},
        session_options={"heartbeat_interval": 0.05, "ack_timeout": 0.15},
        **options,
    )
    window.show()
    return window, sims


def test_gives_up_after_the_last_attempt(qapp, run):
    async def scenario():
        window, sims = make_sim_window(reconnect_delay=0.02, reconnect_attempts=3)
        window.connection_bar.connect_button.click()
        await wait_until(lambda: window.session is not None and window.session.is_ready)
        broken_factory_calls = []

        def broken():
            broken_factory_calls.append(1)
            raise ConnectionError("robot is gone")

        window._last_connect = ("Simulator", broken)
        sims[0].simulate_disconnect()
        await wait_until(lambda: "Could not reconnect after 3 attempts" in log_text(window))
        assert len(broken_factory_calls) == 3
        bar = window.connection_bar
        assert bar.connect_button.text() == "Connect" and bar.reconnect_text is None
        window.close()

    run(scenario())


def test_stop_reconnecting_button(qapp, run):
    async def scenario():
        window, sims = make_sim_window(reconnect_delay=5.0)
        bar = window.connection_bar
        bar.connect_button.click()
        await wait_until(lambda: window.session is not None and window.session.is_ready)
        sims[0].simulate_disconnect()
        await wait_until(lambda: bar.reconnect_text is not None)
        assert bar.connect_button.text() == "Stop reconnecting"
        assert bar.connect_button.isEnabled()
        assert bar.status_label.text().startswith("Reconnecting")
        bar.connect_button.click()
        assert bar.reconnect_text is None and bar.connect_button.text() == "Connect"
        assert "Stopped reconnecting" in log_text(window)
        await asyncio.sleep(0.1)
        assert len(sims) == 1
        window.close()

    run(scenario())


def test_no_reconnect_after_a_deliberate_disconnect(qapp, run):
    async def scenario():
        window, sims = make_sim_window(reconnect_delay=0.02)
        bar = window.connection_bar
        bar.connect_button.click()
        await wait_until(lambda: window.session is not None and window.session.is_ready)
        bar.connect_button.click()  # Disconnect
        await wait_until(lambda: window.session.state is SessionState.DISCONNECTED)
        await asyncio.sleep(0.15)
        assert len(sims) == 1 and bar.reconnect_text is None
        window.close()

    run(scenario())


def test_auto_reconnect_can_be_turned_off(qapp, run):
    async def scenario():
        window, sims = make_sim_window(auto_reconnect=False, reconnect_delay=0.02)
        window.connection_bar.connect_button.click()
        await wait_until(lambda: window.session is not None and window.session.is_ready)
        sims[0].simulate_disconnect()
        await wait_until(lambda: window.session.state is SessionState.DISCONNECTED)
        await asyncio.sleep(0.15)
        assert len(sims) == 1
        window.close()

    run(scenario())
