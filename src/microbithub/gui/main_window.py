"""Main window: connection bar, card grid and terminal, wired to a DeviceSession."""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Coroutine
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDesktopServices,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core.logger import RECORDING_SUFFIX, CsvLogger, Recorder, RecordingError, read_recording
from ..core.model import Card, CardType, ports_for
from ..core.profile import (
    PROFILE_SUFFIX,
    DriveSettings,
    Profile,
    ProfileError,
    load_profile,
    save_profile,
)
from ..core.session import DeviceSession, SessionState
from ..input.gamepad import GamepadBackend, GamepadPoller
from ..transport.base import Transport
from ..transport.ble import BleTransport, scan_microbits
from ..transport.replay import ReplayTransport
from ..transport.serial import SerialTransport, list_microbits
from ..transport.sim import SimTransport
from . import theme
from .bridge import SessionBridge
from .card_grid import CardGrid
from .cards import CardWidget
from .connection_bar import ConnectionBar
from .drive import DriveController, KeyboardDriveFilter
from .terminal import Terminal

#: Creates a new transport for each connect. Transports listed in
#: ``device_listers`` are called with the chosen device id, others with nothing.
TransportFactory = Callable[..., Transport]
#: Returns the devices to choose from as ``(label, device id)`` pairs, directly
#: or as an awaitable (a Bluetooth scan takes seconds and runs in the background).
DeviceList = list[tuple[str, str]]
DeviceLister = Callable[[], DeviceList | Awaitable[DeviceList]]

USB_SERIAL = "USB serial"
BLUETOOTH = "Bluetooth"

#: Auto-reconnect after an unexpected loss: attempts and seconds between them.
#: A micro:bit advertises again ~3.5 s after a BLE disconnect, sometimes later.
RECONNECT_ATTEMPTS = 20
RECONNECT_DELAY = 3.0

SPEEDS = (25, 40, 60, 80, 100)

REPO_URL = "https://github.com/Iffwat/ElviraMicrobitHub"
USER_GUIDE_URL = f"{REPO_URL}/blob/main/docs/user-guide.md"
BLOCKS_URL = f"{REPO_URL}/blob/main/docs/blocks.md"


async def _scan_bluetooth() -> DeviceList:
    return [(d.label, d.address) for d in await scan_microbits()]


def default_transports() -> dict[str, TransportFactory]:
    return {
        "Simulator": lambda: SimTransport(latency=0.02),
        USB_SERIAL: lambda device: SerialTransport(device),
        BLUETOOTH: lambda device: BleTransport(device),
    }


def default_device_listers() -> dict[str, DeviceLister]:
    return {
        USB_SERIAL: lambda: [(p.label, p.device) for p in list_microbits()],
        BLUETOOTH: _scan_bluetooth,
    }


class MainWindow(QMainWindow):
    """The dashboard.

    Args:
        transports: name -> factory creating a new transport for each connect.
            Defaults to the simulator, USB serial and Bluetooth.
        device_listers: name -> function listing the devices of that transport.
            Defaults to micro:bits on USB and Bluetooth when ``transports`` is
            not given.
        auto_reconnect: after an unexpected loss of the link, try to connect
            again (``reconnect_attempts`` times, ``reconnect_delay`` apart).
        session_options: extra keyword arguments for :class:`DeviceSession`
            (tests use shorter timeouts).
        settings: where to remember the theme and the last layout between runs
            (``None`` = remember nothing; tests leave it out).
        gamepad_backend: reads a gamepad for driving (``None`` = no gamepad).
    """

    def __init__(
        self,
        transports: dict[str, TransportFactory] | None = None,
        session_options: dict[str, Any] | None = None,
        device_listers: dict[str, DeviceLister] | None = None,
        *,
        auto_reconnect: bool = True,
        reconnect_attempts: int = RECONNECT_ATTEMPTS,
        reconnect_delay: float = RECONNECT_DELAY,
        settings: QSettings | None = None,
        gamepad_backend: GamepadBackend | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("MicrobitHub")
        self.resize(1100, 720)
        self.setMinimumSize(640, 420)

        if transports is None:
            transports = default_transports()
            if device_listers is None:
                device_listers = default_device_listers()
        self.transports = transports
        self.device_listers = device_listers or {}
        self.auto_reconnect = auto_reconnect
        self.reconnect_attempts = reconnect_attempts
        self.reconnect_delay = reconnect_delay
        self._last_connect: tuple[str, Callable[[], Transport]] | None = None
        self._user_disconnect = False
        self._was_ready = False
        self._reconnect_task: asyncio.Task | None = None
        self._scan_task: asyncio.Task | None = None
        self.session_options = session_options or {}
        self.session: DeviceSession | None = None
        self._tasks: set[asyncio.Task] = set()
        self._closing = False
        self.settings = settings
        #: A recording is being replayed (controls locked, no driving).
        self.replaying = False
        self.csv_logger: CsvLogger | None = None
        self.recorder: Recorder | None = None
        self.profile_path: Path | None = None

        self.bridge = SessionBridge(self)
        self.connection_bar = ConnectionBar(
            list(self.transports), device_transports=set(self.device_listers)
        )
        self.grid = CardGrid()
        self.terminal = Terminal()

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.grid)
        splitter.addWidget(self.terminal)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([520, 160])

        self.edit_banner = self._build_edit_banner()

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.connection_bar)
        layout.addWidget(self.edit_banner)
        layout.addWidget(splitter, 1)
        self.setCentralWidget(central)

        self.status_label = QLabel("Disconnected")
        self.drive_label = QLabel()
        self.gamepad_label = QLabel()
        self.record_label = QLabel()
        self.record_label.setStyleSheet("color: #e74c3c; font-weight: 600;")
        self.statusBar().addWidget(self.status_label, 1)
        for w in (self.drive_label, self.gamepad_label, self.record_label):
            self.statusBar().addPermanentWidget(w)
        self.statusBar().addPermanentWidget(QLabel(f"v{__version__}"))

        # Space = emergency stop anywhere in the window. Text boxes keep Space for
        # typing (Qt gives a focused QLineEdit priority over shortcuts).
        self.estop_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Space), self)
        self.estop_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self.estop_shortcut.activated.connect(self.request_estop)

        # Keyboard (WASD) and gamepad driving.
        self.drive = DriveController(self.grid.request_value, self._view_card, self)
        self.drive.statusChanged.connect(self._on_drive_status)
        self.key_filter = KeyboardDriveFilter(self, self.drive)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self.key_filter)
        self.gamepad: GamepadPoller | None = None

        self._build_menus()
        self._wire()
        self._restore_settings()
        self._refresh_drive()
        self._update_actions()
        if gamepad_backend is not None:
            self.attach_gamepad(gamepad_backend)
        self.refresh_devices(self.connection_bar.transport_box.currentText())

    # ------------------------------------------------------------------ setup

    def _build_menus(self) -> None:
        def add(menu: QMenu, text: str, slot, shortcut=None, checkable=False) -> QAction:
            act = QAction(text, self)
            if shortcut is not None:
                act.setShortcut(QKeySequence(shortcut))
            act.setCheckable(checkable)
            act.triggered.connect(slot)
            menu.addAction(act)
            return act

        file_menu = self.menuBar().addMenu("&File")
        add(file_menu, "&Open layout…", self.ask_open_profile, QKeySequence.StandardKey.Open)
        add(file_menu, "&Save layout", self.ask_save_profile, QKeySequence.StandardKey.Save)
        add(
            file_menu,
            "Save layout &as…",
            lambda: self.ask_save_profile(save_as=True),
            QKeySequence.StandardKey.SaveAs,
        )
        file_menu.addSeparator()
        self.csv_action = add(file_menu, "Start &CSV log…", self.toggle_csv_log)
        self.record_action = add(file_menu, "Start &recording…", self.toggle_recording, "Ctrl+R")
        self.replay_action = add(file_menu, "Re&play a recording…", self.ask_replay)
        file_menu.addSeparator()
        add(file_menu, "&Quit", self.close, QKeySequence.StandardKey.Quit)

        view_menu = self.menuBar().addMenu("&View")
        self.edit_action = add(view_menu, "&Edit layout", self.set_editing, "Ctrl+E", True)
        add(view_menu, "&Reset layout", self.reset_layout)
        view_menu.addSeparator()
        theme_menu = view_menu.addMenu("&Theme")
        self.theme_group = QActionGroup(self)
        self.theme_actions: dict[str, QAction] = {}
        for name in theme.THEMES:
            act = QAction(theme.THEME_LABELS[name], self)
            act.setCheckable(True)
            act.setData(name)
            self.theme_group.addAction(act)
            theme_menu.addAction(act)
            self.theme_actions[name] = act
        self.theme_actions[theme.current_theme()].setChecked(True)
        self.theme_group.triggered.connect(self._on_theme_action)
        view_menu.addSeparator()
        add(view_menu, "&Clear terminal", self.terminal.clear, "Ctrl+L")

        self.drive_menu = self.menuBar().addMenu("&Drive")
        self.drive_menu.aboutToShow.connect(self._fill_drive_menu)
        self._fill_drive_menu()

        help_menu = self.menuBar().addMenu("&Help")
        add(help_menu, "&User guide", lambda: self._open_url(USER_GUIDE_URL), "F1")
        add(help_menu, "&MakeCode blocks", lambda: self._open_url(BLOCKS_URL))
        add(help_menu, "&Keyboard and gamepad", self._show_drive_help)
        help_menu.addSeparator()
        add(help_menu, "&About MicrobitHub", self._show_about)

    def _build_edit_banner(self) -> QFrame:
        banner = QFrame()
        banner.setObjectName("editBanner")
        banner.setStyleSheet(
            "#editBanner { background: palette(highlight); border-radius: 6px; }"
            "#editBanner QLabel { color: palette(highlighted-text); }"
        )
        row = QHBoxLayout(banner)
        row.setContentsMargins(10, 4, 6, 4)
        row.addWidget(
            QLabel(
                "<b>Editing layout</b> — drag a card to move it, drag its corner to resize, "
                "double-click to rename, right-click for more. Controls are locked."
            ),
            1,
        )
        done = QPushButton("Done")
        done.clicked.connect(lambda: self.set_editing(False))
        row.addWidget(done)
        banner.hide()
        return banner

    def _wire(self) -> None:
        bar, bridge = self.connection_bar, self.bridge
        bar.connectRequested.connect(self.request_connect)
        bar.devicesRequested.connect(self.refresh_devices)
        bar.cancelReconnectRequested.connect(self.cancel_reconnect)
        bar.disconnectRequested.connect(self.request_disconnect)
        bar.estopRequested.connect(self.request_estop)
        bar.resumeRequested.connect(self.request_resume)
        self.grid.valueRequested.connect(self._on_value_requested)
        self.grid.layoutChanged.connect(self._refresh_drive)
        self.grid.portRequested.connect(self.request_rewire)

        bridge.stateChanged.connect(self._on_state)
        bridge.cardsCleared.connect(self.grid.clear)
        bridge.cardAdded.connect(self.grid.add_card)
        bridge.cardAdded.connect(self._on_card_added)
        bridge.valueChanged.connect(self.grid.update_value)
        bridge.valueChanged.connect(self._on_value_changed)
        bridge.logReceived.connect(self.terminal.log)
        bridge.logReceived.connect(self._on_log)
        bridge.eventReceived.connect(self._on_event)
        bridge.latencyUpdated.connect(bar.set_latency)
        bridge.linkLost.connect(self._on_link_lost)
        bridge.linkRestored.connect(self._on_link_restored)
        bridge.portChanged.connect(self.grid.update_port)
        bridge.portChanged.connect(self._on_port_changed)
        bridge.error.connect(self.terminal.error)

    # ---------------------------------------------------------------- actions

    def request_connect(self, transport_name: str) -> None:
        if self.session is not None and self.session.state is not SessionState.DISCONNECTED:
            return
        self.cancel_reconnect(quiet=True)
        factory = self.transports.get(transport_name)
        if factory is None:
            self.terminal.error(f"Transport {transport_name!r} is not available yet")
            return
        if transport_name in self.device_listers:
            device = self.connection_bar.selected_device()
            if device is None:
                self.terminal.error("No micro:bit selected: press ⟳ to look for one")
                return
            name = f"{transport_name} ({device})"
            self.spawn(self.connect_device(name, lambda: factory(device)), "Connect")
            return
        self.spawn(self.connect_device(transport_name, factory), "Connect")

    def refresh_devices(self, transport_name: str) -> None:
        lister = self.device_listers.get(transport_name)
        if lister is None:
            return
        try:
            result = lister()
        except Exception as exc:  # noqa: BLE001 - shown to the user
            self.terminal.error(f"Could not list devices: {exc}")
            result = []
        if inspect.isawaitable(result):
            if self._scan_task is not None and not self._scan_task.done():
                return  # a scan is already running
            self.connection_bar.set_scanning()
            self._scan_task = self.spawn(self._finish_scan(transport_name, result), "Scan")
            return
        self.connection_bar.set_devices(result)

    async def _finish_scan(self, transport_name: str, result: Awaitable[DeviceList]) -> None:
        try:
            devices = await result
        except Exception as exc:  # noqa: BLE001 - e.g. Bluetooth switched off
            self.terminal.error(f"Bluetooth scan failed: {exc}")
            devices = []
        if self.connection_bar.transport_box.currentText() == transport_name:
            self.connection_bar.set_devices(devices)
            if not devices:
                self.terminal.warning(
                    "No micro:bit found over Bluetooth (is it on, nearby and running the "
                    "MicrobitHub firmware?)"
                )
        else:
            self.connection_bar.scanning = False

    # -------------------------------------------------------------- reconnect

    def cancel_reconnect(self, quiet: bool = False) -> None:
        task, self._reconnect_task = self._reconnect_task, None
        if task is not None and not task.done():
            task.cancel()
            if not quiet:
                self.terminal.info("Stopped reconnecting")
        self.connection_bar.set_reconnecting(None)

    def _start_reconnect(self) -> None:
        if self._last_connect is None or self._reconnect_task is not None:
            return
        name, factory = self._last_connect
        self._reconnect_task = self.spawn(self._reconnect_loop(name, factory), "Reconnect")

    async def _reconnect_loop(self, name: str, factory: Callable[[], Transport]) -> None:
        bar = self.connection_bar
        try:
            for attempt in range(1, self.reconnect_attempts + 1):
                bar.set_reconnecting(f"Reconnecting… ({attempt}/{self.reconnect_attempts})")
                await asyncio.sleep(self.reconnect_delay)
                if await self.connect_device(name, factory, quiet=True):
                    self.terminal.info("Reconnected")
                    return
            self.terminal.error(
                f"Could not reconnect after {self.reconnect_attempts} attempts; "
                "press Connect to try again"
            )
        finally:
            if self._reconnect_task is asyncio.current_task():
                self._reconnect_task = None
            bar.set_reconnecting(None)

    def request_disconnect(self) -> None:
        self.spawn(self.disconnect_device(), "Disconnect")

    def request_estop(self) -> None:
        session = self.session
        if session is None or not session.is_ready:
            return
        self.drive.stop()
        self.terminal.warning("EMERGENCY STOP sent")
        self.spawn(session.estop(), "E-Stop")

    def request_resume(self) -> None:
        session = self.session
        if session is None or not session.is_ready:
            return
        self.terminal.info("Resume sent")
        self.spawn(session.resume(), "Resume")

    async def connect_device(
        self, name: str, factory: TransportFactory, *, quiet: bool = False
    ) -> bool:
        """Connect with a new transport from ``factory``.

        ``quiet``: reconnect attempts log failures as one short line.
        """
        if not quiet:
            self.terminal.info(f"Connecting via {name}…")
        try:
            session = DeviceSession(factory(), **self.session_options)
            self.session = session
            self.bridge.attach(session)
            self._user_disconnect = False
            await session.connect()
        except Exception as exc:  # noqa: BLE001 - shown to the user
            if quiet:
                self.terminal.info(f"Not reachable yet: {exc}")
            else:
                self.terminal.error(f"Connect failed: {exc}")
            return False
        self._last_connect = (name, factory)
        info = session.device_info
        if info is not None:
            self.terminal.info(
                f"Connected to {info.name} (firmware {info.firmware}), {len(session.cards)} cards"
            )
        return True

    async def disconnect_device(self) -> None:
        session = self.session
        if session is None or session.state is SessionState.DISCONNECTED:
            return
        self.drive.set_enabled(False)
        if session.is_ready:
            # Stop the motors right away instead of waiting for the watchdog.
            for card in list(session.cards.values()):
                if card.type is CardType.MOTOR and card.value != 0:
                    try:
                        await session.set_value(card.id, 0, wait_ack=False)
                    except Exception:  # noqa: BLE001 - disconnecting anyway
                        break
        self._user_disconnect = True
        await session.disconnect()
        self.terminal.info("Disconnected")

    def spawn(self, coro: Coroutine[Any, Any, Any], what: str) -> asyncio.Task:
        """Run a coroutine on the asyncio loop; errors go to the terminal."""
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)

        def done(t: asyncio.Task) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and t.exception() is not None:
                self.terminal.error(f"{what} failed: {t.exception()}")

        task.add_done_callback(done)
        return task

    # ----------------------------------------------------------------- wiring

    def request_rewire(self, card_id: str, port: str) -> None:
        self.spawn(self.rewire(card_id, port), f"Rewire {card_id}")

    async def rewire(self, card_id: str, port: str) -> bool:
        """Ask the micro:bit to drive/read ``card_id`` on another port or pin."""
        session = self.session
        if session is None or not session.is_ready or self.replaying:
            self.terminal.error("Connect to the robot to change its wiring")
            return False
        return await session.set_port(card_id, port)

    async def apply_layout_wiring(self) -> None:
        """Send the layout's wiring to the micro:bit (after connecting or opening a layout).

        The micro:bit forgets dashboard wiring when it restarts, so this runs on
        every connect. Cards it doesn't have, or ports it can't use, are skipped.
        """
        session = self.session
        if session is None or not session.is_ready or self.replaying:
            return
        for layout in list(self.grid.layouts.values()):
            card = session.cards.get(layout.id)
            if layout.port is None or card is None or card.port is None:
                continue
            if card.port == layout.port:
                continue
            if layout.port not in ports_for(card.type):
                self.terminal.warning(f"Layout wiring {layout.id} → {layout.port} skipped")
                continue
            if not await session.set_port(layout.id, layout.port):
                self.terminal.warning(f"Layout wiring {layout.id} → {layout.port} not applied")

    def _on_port_changed(self, card: Card) -> None:
        session = self.session
        if session is None or not session.is_ready:
            return  # the ports reported while connecting are not a change
        self.grid.layout_for(card.id).port = card.port
        name = self.grid.view_card(card).label or card.id
        self.terminal.info(f"Wiring: {name} ({card.id}) now uses {card.port}")

    # ---------------------------------------------------------------- layouts

    def set_editing(self, editing: bool) -> None:
        editing = bool(editing)
        self.edit_action.setChecked(editing)
        self.edit_banner.setVisible(editing)
        self.grid.set_editing(editing)
        self._update_drive_enabled()

    def reset_layout(self) -> None:
        self.grid.reset_layout()
        self.terminal.info("Layout reset")

    def open_profile(self, path: str | Path) -> bool:
        try:
            profile = load_profile(path)
        except ProfileError as exc:
            self.terminal.error(f"Could not open layout {Path(path).name}: {exc}")
            QMessageBox.warning(
                self, "Open layout", f"{Path(path).name} is not a valid layout:\n\n{exc}"
            )
            return False
        self.grid.apply_profile(profile)
        self.profile_path = Path(path)
        if self.session is not None and self.session.is_ready:
            self.spawn(self.apply_layout_wiring(), "Wiring")
        missing = [c.id for c in profile.cards if self.grid.cards and c.id not in self.grid.cards]
        self.terminal.info(f"Layout loaded: {Path(path).name}")
        if missing:
            self.terminal.warning(
                f"This micro:bit has no card {', '.join(missing)} (kept in the layout)"
            )
        self._update_title()
        return True

    def save_profile(self, path: str | Path) -> Path | None:
        try:
            written = save_profile(self.grid.profile(), path)
        except OSError as exc:
            self.terminal.error(f"Could not save layout: {exc.strerror or exc}")
            return None
        self.profile_path = written
        self.terminal.info(f"Layout saved: {written.name}")
        self._update_title()
        return written

    def ask_open_profile(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open layout",
            self._dialog_dir(),
            f"MicrobitHub layout (*{PROFILE_SUFFIX} *.json)",
        )
        if path:
            self.open_profile(path)

    def ask_save_profile(self, save_as: bool = False) -> None:
        path: str | Path | None = self.profile_path
        if save_as or path is None:
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Save layout",
                str(Path(self._dialog_dir()) / f"layout{PROFILE_SUFFIX}"),
                f"MicrobitHub layout (*{PROFILE_SUFFIX})",
            )
        if path:
            self.save_profile(path)

    def _dialog_dir(self) -> str:
        if self.profile_path is not None:
            return str(self.profile_path.parent)
        return str(Path.home())

    def _update_title(self) -> None:
        name = self.grid.profile_name or (
            self.profile_path.name.removesuffix(PROFILE_SUFFIX) if self.profile_path else ""
        )
        self.setWindowTitle(f"MicrobitHub — {name}" if name else "MicrobitHub")

    # ------------------------------------------------------------ data files

    def start_csv_log(self, path: str | Path) -> bool:
        self.stop_csv_log()
        try:
            self.csv_logger = CsvLogger(path)
        except OSError as exc:
            self.terminal.error(f"Could not start the CSV log: {exc.strerror or exc}")
            return False
        # Start with every current value, so the file is complete on its own.
        for card in self.grid.cards.values():
            self.csv_logger.log_value(card)
        self.terminal.info(f"Logging values to {self.csv_logger.path}")
        self._update_actions()
        return True

    def stop_csv_log(self) -> None:
        logger, self.csv_logger = self.csv_logger, None
        if logger is not None:
            logger.close()
            self.terminal.info(f"CSV log saved: {logger.path.name} ({logger.rows} rows)")
        self._update_actions()

    def toggle_csv_log(self) -> None:
        if self.csv_logger is not None:
            self.stop_csv_log()
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Log values to CSV", str(Path.home() / "microbithub-log.csv"), "CSV (*.csv)"
        )
        if path:
            self.start_csv_log(path)

    def start_recording(self, path: str | Path) -> bool:
        session = self.session
        if session is None or not session.is_ready:
            self.terminal.error("Connect to a micro:bit before recording")
            return False
        if self.replaying:
            self.terminal.error("A replay cannot be recorded again")
            return False
        self.stop_recording()
        info = session.device_info
        try:
            self.recorder = Recorder(
                path,
                session.cards.values(),
                device=(info.name or "") if info else "",
                firmware=(info.firmware or "") if info else "",
            )
        except OSError as exc:
            self.terminal.error(f"Could not start recording: {exc.strerror or exc}")
            return False
        self.terminal.info(f"Recording to {self.recorder.path}")
        self._update_actions()
        return True

    def stop_recording(self) -> None:
        recorder, self.recorder = self.recorder, None
        if recorder is not None:
            recorder.close()
            self.terminal.info(
                f"Recording saved: {recorder.path.name} ({recorder.elapsed:.0f} s, "
                f"{recorder.lines} lines)"
            )
        self._update_actions()

    def toggle_recording(self) -> None:
        if self.recorder is not None:
            self.stop_recording()
            return
        if self.session is None or not self.session.is_ready:
            self.terminal.error("Connect to a micro:bit before recording")
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Record session",
            str(Path.home() / f"session{RECORDING_SUFFIX}"),
            f"MicrobitHub recording (*{RECORDING_SUFFIX})",
        )
        if path:
            self.start_recording(path)

    def start_replay(self, path: str | Path, *, speed: float = 1.0) -> bool:
        """Play a recording back as if it were a connected micro:bit."""
        if self.session is not None and self.session.state is not SessionState.DISCONNECTED:
            self.terminal.error("Disconnect first, then replay")
            return False
        try:
            recording = read_recording(path)
        except RecordingError as exc:
            self.terminal.error(f"Could not replay {Path(path).name}: {exc}")
            return False
        self.cancel_reconnect(quiet=True)
        self.replaying = True
        self.grid.set_read_only(True)
        self._update_drive_enabled()
        minutes, seconds = divmod(int(recording.duration), 60)
        self.terminal.info(
            f"Replaying {Path(path).name} ({minutes}:{seconds:02d}, recorded {recording.created})"
        )
        task = self.spawn(
            self.connect_device(
                f"Replay ({Path(path).name})", lambda: ReplayTransport(recording, speed=speed)
            ),
            "Replay",
        )

        def failed(t: asyncio.Task) -> None:
            if t.cancelled() or not t.result():
                self.replaying = False
                self.grid.set_read_only(False)

        task.add_done_callback(failed)
        return True

    def ask_replay(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Replay a recording",
            str(Path.home()),
            f"MicrobitHub recording (*{RECORDING_SUFFIX})",
        )
        if path:
            self.start_replay(path)

    def _update_actions(self) -> None:
        if not hasattr(self, "csv_action"):
            return
        self.csv_action.setText("Stop &CSV log" if self.csv_logger else "Start &CSV log…")
        self.record_action.setText("Stop &recording" if self.recorder else "Start &recording…")
        connected = self.session is not None and self.session.state is not SessionState.DISCONNECTED
        self.replay_action.setEnabled(not connected)
        self.record_action.setEnabled(self.recorder is not None or not self.replaying)
        marks = []
        if self.recorder is not None:
            marks.append("● REC")
        if self.csv_logger is not None:
            marks.append("CSV")
        if self.replaying:
            marks.append("▶ REPLAY")
        self.record_label.setText("  ".join(marks))

    # ---------------------------------------------------------------- driving

    def _view_card(self, card_id: str) -> Card | None:
        card = self.grid.cards.get(card_id)
        return self.grid.view_card(card) if card is not None else None

    def _refresh_drive(self) -> None:
        self.drive.configure(self.grid.drive, self.grid.cards)
        self._update_drive_label()

    def _update_drive_enabled(self) -> None:
        ready = self.session is not None and self.session.is_ready
        self.drive.set_enabled(ready and not self.grid.editing and not self.replaying)
        self._update_drive_label()

    def _update_drive_label(self, status: str = "") -> None:
        if status:
            self.drive_label.setText(status)
        elif self.drive.target is not None and self.drive.enabled:
            inputs = [
                n
                for n, on in (
                    ("WASD", self.grid.drive.keyboard),
                    ("gamepad", self.grid.drive.gamepad),
                )
                if on
            ]
            self.drive_label.setText(
                f"{' / '.join(inputs)} → {self.drive.target.describe()}" if inputs else ""
            )
        else:
            self.drive_label.setText("")

    def _on_drive_status(self, status: str) -> None:
        self._update_drive_label(status)

    def set_drive_option(self, **changes: Any) -> None:
        """Change drive settings (``target``, ``left``, ``speed``, ``keyboard`` …)."""
        self.grid.drive = DriveSettings.model_validate({**self.grid.drive.model_dump(), **changes})
        self._refresh_drive()

    def _fill_drive_menu(self) -> None:
        menu = self.drive_menu
        menu.clear()
        drive = self.grid.drive

        def check(text: str, checked: bool, slot, enabled: bool = True) -> QAction:
            act = menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(checked)
            act.setEnabled(enabled)
            act.triggered.connect(slot)
            return act

        check("&Keyboard (W A S D)", drive.keyboard, lambda on: self.set_drive_option(keyboard=on))
        pad_text = "&Gamepad"
        if self.gamepad is None:
            pad_text += " (not available)"
        elif self.gamepad.name:
            pad_text += f" ({self.gamepad.name})"
        check(
            pad_text,
            drive.gamepad,
            lambda on: self.set_drive_option(gamepad=on),
            enabled=self.gamepad is not None,
        )
        menu.addSeparator()

        target_menu = menu.addMenu("&Drives")
        target_group = QActionGroup(target_menu)
        current = self.drive.target
        joysticks = [c.id for c in self.grid.cards.values() if c.type is CardType.JOYSTICK]
        motors = [c.id for c in self.grid.cards.values() if c.type is CardType.MOTOR][:4]
        options: list[tuple[str, dict[str, Any], bool]] = [
            ("Automatic", {"target": "auto"}, drive.target == "auto"),
        ]
        for jid in joysticks:
            options.append(
                (
                    f"Joystick {jid}",
                    {"target": "joystick", "joystick": jid},
                    drive.target == "joystick" and current is not None and current.cards == (jid,),
                )
            )
        for left in motors:
            for right in motors:
                if left != right:
                    options.append(
                        (
                            f"Motors {left} (left) + {right} (right)",
                            {"target": "motors", "left": left, "right": right},
                            drive.target == "motors"
                            and current is not None
                            and current.cards == (left, right),
                        )
                    )
        options.append(("Nothing (driving off)", {"target": "off"}, drive.target == "off"))
        for text, changes, checked in options:
            act = target_menu.addAction(text)
            act.setCheckable(True)
            act.setChecked(checked)
            target_group.addAction(act)
            act.triggered.connect(lambda _on=False, c=changes: self.set_drive_option(**c))
        if current is not None and drive.target == "auto":
            target_menu.addSeparator()
            target_menu.addAction(f"(now: {current.describe()})").setEnabled(False)

        speed_menu = menu.addMenu("&Top speed")
        speed_group = QActionGroup(speed_menu)
        for pct in SPEEDS:
            act = speed_menu.addAction(f"{pct} %")
            act.setCheckable(True)
            act.setChecked(drive.speed == pct)
            speed_group.addAction(act)
            act.triggered.connect(lambda _on=False, p=pct: self.set_drive_option(speed=p))

    def attach_gamepad(self, backend: GamepadBackend | None) -> None:
        """Start reading a gamepad (the app does this just after the window shows)."""
        if backend is None or self.gamepad is not None:
            return
        self.gamepad = GamepadPoller(backend, self)
        self.gamepad.stickMoved.connect(self.drive.set_gamepad)
        self.gamepad.estopPressed.connect(self._on_gamepad_estop)
        self.gamepad.connectedChanged.connect(self._on_gamepad_connected)
        self.gamepad.start()

    def _on_gamepad_estop(self) -> None:
        if self.session is not None and self.session.is_ready and not self.replaying:
            self.terminal.warning("Gamepad: emergency stop button")
            self.request_estop()

    def _on_gamepad_connected(self, name: str) -> None:
        if name:
            self.gamepad_label.setText(f"🎮 {name}")
            self.terminal.info(f"Gamepad connected: {name}")
        else:
            self.gamepad_label.setText("")
            self.terminal.info("Gamepad disconnected")

    # ---------------------------------------------------------------- themes

    def set_theme(self, name: str) -> None:
        name = theme.apply_theme(name)
        self.theme_actions[name].setChecked(True)

    def _on_theme_action(self, act: QAction) -> None:
        self.set_theme(act.data())

    # -------------------------------------------------------------- settings

    def _restore_settings(self) -> None:
        if self.settings is None:
            return
        name = str(self.settings.value("theme", "system"))
        if name != "system":
            self.set_theme(name)
        text = self.settings.value("layout")
        if text:
            try:
                self.grid.apply_profile(Profile.from_json(str(text)))
            except ProfileError as exc:
                self.terminal.warning(f"Last layout not restored: {exc}")
        path = self.settings.value("layout_path")
        if path:
            self.profile_path = Path(str(path))
        self._update_title()

    def _save_settings(self) -> None:
        if self.settings is None:
            return
        self.settings.setValue("theme", theme.current_theme())
        self.settings.setValue("layout", self.grid.profile().to_json())
        if self.profile_path is not None:
            self.settings.setValue("layout_path", str(self.profile_path))
        self.settings.sync()

    # --------------------------------------------------------------- handlers

    def _on_value_requested(self, card_id: str, value: object, wait_ack: bool) -> None:
        session = self.session
        if session is None or not session.is_ready:
            return
        self.spawn(session.set_value(card_id, value, wait_ack=wait_ack), f"Set {card_id}")

    def _on_card_added(self, card: Card) -> None:
        if self.recorder is not None and self.session is not None and self.session.is_ready:
            self.recorder.card_added(card)  # re-declared during the session

    def _on_value_changed(self, card: Card) -> None:
        if self.csv_logger is not None:
            self.csv_logger.log_value(card)
        if self.recorder is not None:
            self.recorder.value_changed(card)

    def _on_log(self, text: str) -> None:
        if self.recorder is not None:
            self.recorder.log(text)

    def _on_state(self, state: SessionState) -> None:
        lost = (
            state is SessionState.DISCONNECTED
            and self._was_ready
            and not self._user_disconnect
            and not self._closing
        )
        self._was_ready = state is SessionState.READY
        self.connection_bar.set_state(state)
        if lost and self.auto_reconnect and not self.replaying:
            self._start_reconnect()
        self.grid.set_live(state is SessionState.READY)
        if state is SessionState.DISCONNECTED and self.replaying:
            self.replaying = False
            self.grid.set_read_only(False)
        if state is SessionState.READY:
            self._refresh_drive()
            if not self.replaying:
                self.spawn(self.apply_layout_wiring(), "Wiring")
        self._update_drive_enabled()
        self._update_actions()
        session = self.session
        if state is SessionState.READY and session is not None and session.device_info:
            info = session.device_info
            self.status_label.setText(
                f"Connected to {info.name} · firmware {info.firmware} · {len(session.cards)} cards"
            )
        else:
            self.status_label.setText(self.connection_bar.status_label.text())

    def _on_event(self, name: str) -> None:
        self.terminal.device_event(name)
        if self.recorder is not None:
            self.recorder.event(name)
        if name == "ESTOP":
            self.connection_bar.set_estopped(True)
        elif name == "RESUME":
            self.connection_bar.set_estopped(False)
        elif name == "WATCHDOG":
            self.terminal.warning("Watchdog: the micro:bit stopped the motors (no heartbeat)")

    def _on_link_lost(self) -> None:
        self.connection_bar.set_link_ok(False)
        self.drive.stop()
        self.terminal.warning("Link lost: no data from the micro:bit")

    def _on_link_restored(self) -> None:
        self.connection_bar.set_link_ok(True)
        self.terminal.info("Link restored")

    # ------------------------------------------------------------------ misc

    def card_widget(self, card_id: str) -> CardWidget:
        """The widget for ``card_id`` (used by tests)."""
        return self.grid.widgets[card_id]

    def closeEvent(self, event: QCloseEvent) -> None:
        self.cancel_reconnect(quiet=True)
        if self._scan_task is not None:
            self._scan_task.cancel()
        session = self.session
        if session is not None and session.state is not SessionState.DISCONNECTED:
            if not self._closing:
                # Disconnect cleanly (motors to 0), then close for real.
                self._closing = True
                event.ignore()
                task = self.spawn(self.disconnect_device(), "Disconnect")
                task.add_done_callback(lambda _t: self.close())
                return
        self.bridge.detach()
        self.stop_csv_log()
        self.stop_recording()
        self.drive.set_enabled(False)
        if self.gamepad is not None:
            self.gamepad.close()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self.key_filter)
        self._save_settings()
        super().closeEvent(event)

    def _show_drive_help(self) -> None:
        QMessageBox.information(
            self,
            "Keyboard and gamepad",
            "<b>Emergency stop</b>: Space, the red STOP button, or gamepad button B / ○.<br><br>"
            "<b>Driving</b> (Drive menu): hold <b>W A S D</b>, or use the gamepad's left stick "
            "or D-pad. It drives the first joystick card, or else the first two motors "
            "(left + right). Let go and the robot stops.<br>"
            "Keys are ignored while a text box has focus, in edit mode and during a replay.<br><br>"
            "<b>Shortcuts</b>: Ctrl+E edit layout · Ctrl+O / Ctrl+S open / save layout · "
            "Ctrl+R start/stop recording · Ctrl+L clear terminal.",
        )

    def _open_url(self, url: str) -> None:
        if not QDesktopServices.openUrl(QUrl(url)):
            self.terminal.info(f"Open this page in a browser: {url}")

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About MicrobitHub",
            f"<b>MicrobitHub</b> v{__version__}<br>Dashboard for micro:bit + Motion:bit robots."
            f'<br><br><a href="{USER_GUIDE_URL}">User guide</a> · '
            f'<a href="{BLOCKS_URL}">MakeCode blocks</a> · '
            f'<a href="{REPO_URL}">Source code</a>',
        )
