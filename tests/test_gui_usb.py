"""The window's USB serial path: device picker, connect, unplug.

Uses FakeSerial (a simulator behind a fake COM port) on a real qasync loop.
"""

import asyncio

import pytest
import qasync
from PySide6.QtWidgets import QApplication

from microbithub.core.session import SessionState
from microbithub.gui.main_window import USB_SERIAL, MainWindow
from microbithub.transport.serial import SerialTransport
from microbithub.transport.sim import SimTransport
from serial_fakes import FakeSerial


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


class Rig:
    def __init__(self, devices):
        self.devices = devices
        self.ports: list[FakeSerial] = []
        self.opened: list[str] = []

    def factory(self, device):
        def open_port(dev, baudrate):
            port = FakeSerial()
            self.ports.append(port)
            self.opened.append(dev)
            return port

        return SerialTransport(device, serial_factory=open_port)

    def window(self):
        w = MainWindow(
            transports={
                "Simulator": lambda: SimTransport(animate=False),
                USB_SERIAL: self.factory,
            },
            device_listers={USB_SERIAL: lambda: list(self.devices)},
            session_options={"heartbeat_interval": 0.05, "ack_timeout": 0.15},
            reconnect_delay=0.1,
        )
        w.show()
        return w

    def close(self):
        for p in self.ports:
            p.shutdown()


@pytest.fixture
def rig():
    r = Rig([("COM9  micro:bit", "COM9"), ("COM11  micro:bit", "COM11")])
    yield r
    r.close()


def use_usb(window):
    bar = window.connection_bar
    bar.transport_box.setCurrentText(USB_SERIAL)
    return bar


def test_device_picker_only_for_usb(qapp, rig):
    window = rig.window()
    bar = window.connection_bar
    assert bar.transport_box.currentText() == "Simulator"
    assert bar.device_box.isHidden() and bar.refresh_button.isHidden()

    use_usb(window)
    assert not bar.device_box.isHidden()
    assert [bar.device_box.itemText(i) for i in range(bar.device_box.count())] == [
        "COM9  micro:bit",
        "COM11  micro:bit",
    ]
    assert bar.selected_device() == "COM9" and bar.connect_button.isEnabled()

    # Refresh keeps the chosen device when it is still there.
    bar.device_box.setCurrentIndex(1)
    rig.devices.append(("COM12  micro:bit", "COM12"))
    bar.refresh_button.click()
    assert bar.device_box.count() == 3 and bar.selected_device() == "COM11"

    # Nothing plugged in: no device, Connect disabled.
    rig.devices.clear()
    bar.refresh_button.click()
    assert bar.selected_device() is None
    assert bar.device_box.currentText() == "No micro:bit found"
    assert not bar.connect_button.isEnabled()

    bar.transport_box.setCurrentText("Simulator")
    assert bar.connect_button.isEnabled() and bar.device_box.isHidden()
    window.close()


def test_connect_and_drive_over_usb(qapp, run, rig):
    async def scenario():
        window = rig.window()
        bar = use_usb(window)
        bar.device_box.setCurrentIndex(1)
        bar.connect_button.click()
        await wait_until(lambda: window.session is not None and window.session.is_ready)
        assert rig.opened == ["COM11"]
        assert bar.device_box.isHidden() is False and not bar.device_box.isEnabled()
        assert "M1" in window.grid.widgets

        window._on_value_requested("M1", 150, True)
        await wait_until(lambda: rig.ports[0].sim.cards["M1"].value == 150)

        bar.connect_button.click()  # Disconnect: motors to 0 first, then close
        await wait_until(lambda: window.session.state is SessionState.DISCONNECTED)
        assert rig.ports[0].sim.cards["M1"].value == 0
        await wait_until(lambda: rig.ports[0].closed)  # closes just after the state change
        assert bar.device_box.isEnabled()
        window.close()

    run(scenario())


def test_unplug_while_connected(qapp, run, rig):
    async def scenario():
        window = rig.window()
        bar = use_usb(window)
        bar.connect_button.click()
        await wait_until(lambda: window.session is not None and window.session.is_ready)
        first = window.session
        rig.ports[0].unplug()
        await wait_until(lambda: first.state is SessionState.DISCONNECTED)
        assert "Connection lost" in window.terminal.view.toPlainText()
        # Plugged back in: the window reconnects by itself, with a fresh port.
        await wait_until(lambda: window.session is not first and window.session.is_ready)
        assert len(rig.ports) == 2 and rig.opened == ["COM9", "COM9"]
        assert "Reconnected" in window.terminal.view.toPlainText()
        assert bar.connect_button.text() == "Disconnect"
        window.close()

    run(scenario())


def test_connect_without_device_is_refused(qapp, run):
    rig = Rig([])
    try:
        window = rig.window()
        use_usb(window)
        window.request_connect(USB_SERIAL)
        assert window.session is None and rig.opened == []
        assert "No micro:bit selected" in window.terminal.view.toPlainText()
        window.close()
    finally:
        rig.close()
