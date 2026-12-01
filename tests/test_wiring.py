"""Rewiring cards to other ports / pins (MAP / PIN): protocol, session, grid, window."""

import asyncio

import pytest
import qasync
from PySide6.QtWidgets import QApplication

from microbithub.core.model import Card, CardType, ports_for
from microbithub.core.profile import CardLayout, Profile, ProfileError, save_profile
from microbithub.core.protocol import Map, Pin, ProtocolError, checksum, decode, encode
from microbithub.core.session import DeviceSession
from microbithub.gui.card_grid import CardGrid
from microbithub.gui.main_window import MainWindow
from microbithub.transport.sim import SimTransport

# ----------------------------------------------------------------- protocol


def test_map_and_pin_lines():
    assert encode(Map("M1", "m3")) == f"MAP:M1,M3*{checksum('MAP:M1,M3')}"
    assert encode(Pin("A1", "P2")) == "PIN:A1,P2"
    assert decode("MAP:M1,M3") == Map("M1", "M3")
    assert decode("pin:D2,p12") == Pin("D2", "P12")
    for bad in ("MAP:M1", "MAP:M1,", "MAP:M1,3", "PIN:M1,M100", "MAP:1X,M1"):
        with pytest.raises(ProtocolError):
            decode(bad)


def test_ports_for():
    assert ports_for(CardType.MOTOR) == ("M1", "M2", "M3", "M4")
    assert ports_for(CardType.ANALOG_IN) == ("P0", "P1", "P2")
    assert "P16" in ports_for(CardType.DIGITAL_OUT)
    assert ports_for(CardType.TEXT_IN) == ()


def test_profile_port():
    assert CardLayout(id="M1", port="m3").port == "M3"
    with pytest.raises(ProfileError, match="port"):
        Profile.from_json('{"format": "microbithub-profile", "cards": [{"id": "M1", "port": "x"}]}')


# ------------------------------------------------------------------ session


async def ready_session(**sim_options):
    sim = SimTransport(animate=False, **sim_options)
    session = DeviceSession(sim, heartbeat_interval=None, ack_timeout=0.1)
    await session.connect()
    return session, sim


async def test_sync_reports_ports():
    session, _sim = await ready_session()
    ports = {cid: c.port for cid, c in session.cards.items()}
    assert ports == {
        "M1": "M1",
        "M2": "M2",
        "S1": "S1",
        "A1": "P0",
        "D1": "P1",
        "D2": "P12",
        "T1": None,
        "T2": None,
        "B1": None,
    }
    await session.disconnect()


async def test_set_port_moves_and_swaps():
    session, sim = await ready_session()
    changed = []
    session.port_changed.connect(lambda c: changed.append((c.id, c.port)))

    assert await session.set_port("M1", "M3") is True
    assert session.cards["M1"].port == "M3" and sim.cards["M1"].port == "M3"

    await session.set_value("M2", 100)
    assert await session.set_port("M1", "M2") is True  # taken: swap
    await asyncio.sleep(0.02)
    assert session.cards["M1"].port == "M2" and session.cards["M2"].port == "M3"
    assert session.cards["M2"].value == 0  # stopped before moving
    assert changed[-2:] == [("M1", "M2"), ("M2", "M3")]

    sent = len(sim.received)
    assert await session.set_port("M1", "m2") is True  # already there: nothing sent
    assert len(sim.received) == sent
    await session.disconnect()


async def test_set_port_refused():
    session, _sim = await ready_session()
    errors = []
    session.error.connect(errors.append)
    assert await session.set_port("A1", "P9") is False
    assert errors[-1] == "A1 cannot move to P9: this kind of card cannot use that port"
    assert await session.set_port("D2", "P0") is False  # A1 (analog) can't take P12
    assert "cannot swap" in errors[-1]
    assert session.cards["D2"].port == "P12"
    assert await session.set_port("D1", "P0") is True  # A1 can take P1: swap
    await asyncio.sleep(0.02)
    assert session.cards["A1"].port == "P1"
    with pytest.raises(KeyError):
        await session.set_port("X9", "M1")
    await session.disconnect()


async def test_set_port_retries_a_lost_line():
    session, sim = await ready_session()
    sim.drop_incoming = 1
    assert await session.set_port("M1", "M4") is True
    assert sum(1 for line in sim.received if line.startswith("MAP:")) == 2
    await session.disconnect()


# --------------------------------------------------------------------- grid


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def wired_grid(live=True):
    grid = CardGrid()
    for card in (
        Card("M1", CardType.MOTOR, 0, label="Left", port="M1"),
        Card("M2", CardType.MOTOR, 0, label="Right", port="M2"),
        Card("A1", CardType.ANALOG_IN, 0, label="Light", port="P0"),
        Card("D1", CardType.DIGITAL_IN, 0, label="Bumper", port="P1"),
        Card("D2", CardType.DIGITAL_OUT, 0, label="Lamp", port="P12"),
        Card("T1", CardType.TEXT_IN, ""),
    ):
        grid.add_card(card)
    grid.set_live(live)
    return grid


def menu_texts(menu):
    texts = []
    for action in menu.actions():
        texts.append(action.text())
        if action.menu():
            texts += [a.text() for a in action.menu().actions()]
    return texts


def wiring_actions(menu):
    sub = next(a.menu() for a in menu.actions() if a.text().startswith("Wiring:"))
    return sub.actions()


def test_titles_show_the_pin(qapp):
    grid = wired_grid()
    assert grid.widgets["M1"].title() == "Left (M1)"  # default port: no noise
    assert grid.widgets["A1"].title() == "Light (A1) · pin P0"
    grid.update_port(Card("M1", CardType.MOTOR, 0, label="Left", port="M3"))
    assert grid.widgets["M1"].title() == "Left (M1) · port M3"
    grid.rename_card("M1", "Port wheel")
    assert grid.widgets["M1"].title() == "Port wheel (M1) · port M3"


def test_wiring_menu(qapp):
    grid = wired_grid()
    grid.set_editing(True)
    texts = menu_texts(grid.card_menu("M1"))
    assert "Wiring: M1" in texts and "M2  (swap with Right)" in texts and "M4" in texts
    assert "P0  (swap with Light)" in menu_texts(grid.card_menu("D1"))  # A1 can use P1
    texts = menu_texts(grid.card_menu("D2"))
    assert "P0  (used by Light)" in texts  # analog input can't use P12: no swap
    menu = grid.card_menu("D2")
    assert not next(a for a in wiring_actions(menu) if a.data() == "P0").isEnabled()
    assert not any(t.startswith("Wiring") for t in menu_texts(grid.card_menu("T1")))

    requests = []
    grid.portRequested.connect(lambda cid, port: requests.append((cid, port)))
    next(a for a in wiring_actions(grid.card_menu("M1")) if a.data() == "M4").trigger()
    assert requests == [("M1", "M4")]


def test_wiring_menu_needs_a_connection(qapp):
    grid = wired_grid(live=False)
    grid.set_editing(True)
    assert "Wiring (connect first)" in menu_texts(grid.card_menu("M1"))


def test_reset_keeps_the_wiring(qapp):
    grid = wired_grid()
    grid.apply_profile(Profile(cards=[CardLayout(id="M1", port="M3", title="X", invert=True)]))
    grid.reset_card("M1")
    assert grid.layouts["M1"].port == "M3" and grid.layouts["M1"].title is None
    grid.reset_layout()
    assert grid.layouts["M1"].port == "M3" and not grid.layouts["M1"].invert


# ------------------------------------------------------------------- window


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


def make_window():
    sims = []

    def factory():
        sims.append(SimTransport(animate=False))
        return sims[-1]

    window = MainWindow(
        transports={"Simulator": factory},
        session_options={"heartbeat_interval": 0.05, "ack_timeout": 0.15},
    )
    window.show()
    return window, sims


async def connect(window, sims):
    window.connection_bar.connect_button.click()
    await wait_until(lambda: window.session is not None and window.session.is_ready)
    await asyncio.sleep(0.05)  # let the layout wiring (if any) go out
    return sims[-1]


def test_rewire_from_the_window_is_saved_and_reapplied(run, tmp_path):
    async def scenario():
        window, sims = make_window()
        sim = await connect(window, sims)
        window.set_editing(True)
        window.grid.portRequested.emit("M1", "M2")  # left/right wired the wrong way round
        await wait_until(lambda: sim.cards["M1"].port == "M2" and sim.cards["M2"].port == "M1")
        await wait_until(lambda: window.card_widget("M1").title().endswith("port M2"))
        assert any("now uses M2" in line for line in window.terminal.lines())
        window.set_editing(False)

        window.card_widget("M1").set_from_user(150)  # the card still drives "Left wheel"
        await wait_until(lambda: sim.cards["M1"].value == 150)

        path = window.save_profile(tmp_path / "swapped")
        saved = {c.id: c.port for c in Profile.from_json(path.read_text("utf-8")).cards}
        assert saved["M1"] == "M2" and saved["M2"] == "M1"

        # The micro:bit restarts (back to the block wiring): connecting re-applies it.
        await window.disconnect_device()
        sim2 = await connect(window, sims)
        assert sim2 is not sim
        await wait_until(lambda: sim2.cards["M1"].port == "M2" and sim2.cards["M2"].port == "M1")
        await window.disconnect_device()
        window.close()

    run(scenario())


def test_opening_a_layout_rewires_and_bad_wiring_is_reported(run, tmp_path):
    async def scenario():
        window, sims = make_window()
        sim = await connect(window, sims)
        path = save_profile(
            Profile(cards=[CardLayout(id="A1", port="P2"), CardLayout(id="D1", port="P9")]),
            tmp_path / "wires",
        )
        assert window.open_profile(path)
        await wait_until(lambda: sim.cards["A1"].port == "P2" and sim.cards["D1"].port == "P9")

        assert not await window.rewire("A1", "P12")  # analog input: P0-P2 only
        assert any("cannot move to P12" in line for line in window.terminal.lines())
        assert sim.cards["A1"].port == "P2"
        await window.disconnect_device()
        assert not await window.rewire("A1", "P1")
        window.close()

    run(scenario())
