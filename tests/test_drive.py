"""Keyboard / gamepad driving: target choice, mixing, safety, gamepad polling."""

import pytest
from PySide6.QtWidgets import QApplication

from microbithub.core.model import Card, CardType
from microbithub.core.profile import DriveSettings
from microbithub.gui.drive import (
    DriveController,
    DriveTarget,
    arcade_mix,
    keyboard_stick,
    resolve_target,
)
from microbithub.input.gamepad import GamepadPoller, PadState, shape_axis


@pytest.fixture(scope="module", autouse=True)
def qapp():
    return QApplication.instance() or QApplication([])


def motors(*ids):
    return {i: Card(i, CardType.MOTOR) for i in ids}


def test_resolve_target():
    cards = motors("M1", "M2", "M3")
    assert resolve_target(DriveSettings(), cards) == DriveTarget("motors", ("M1", "M2"))
    chosen = DriveSettings(target="motors", left="M3", right="M1")
    assert resolve_target(chosen, cards) == DriveTarget("motors", ("M3", "M1"))
    # A chosen motor that does not exist falls back to the first two.
    missing = DriveSettings(target="motors", left="M9", right="M1")
    assert resolve_target(missing, cards).cards == ("M1", "M2")
    assert resolve_target(DriveSettings(target="off"), cards) is None
    assert resolve_target(DriveSettings(), motors("M1")) is None

    cards["J1"] = Card("J1", CardType.JOYSTICK)
    cards["J2"] = Card("J2", CardType.JOYSTICK)
    assert resolve_target(DriveSettings(), cards) == DriveTarget("joystick", ("J1",))
    second = DriveSettings(target="joystick", joystick="J2")
    assert resolve_target(second, cards).cards == ("J2",)
    assert resolve_target(DriveSettings(target="joystick"), motors("M1", "M2")) is None


@pytest.mark.parametrize(
    ("x", "y", "expected"),
    [
        (0, 1, (1, 1)),
        (0, -1, (-1, -1)),
        (1, 0, (1, -1)),  # spin right
        (0.5, 1, (1, 1 / 3)),  # scaled so neither side passes 1
        (0, 0, (0, 0)),
    ],
)
def test_arcade_mix(x, y, expected):
    left, right = arcade_mix(x, y)
    assert left == pytest.approx(expected[0]) and right == pytest.approx(expected[1])


def test_keyboard_stick():
    assert keyboard_stick({"up"}) == (0, 1)
    assert keyboard_stick({"up", "down"}) == (0, 0)
    assert keyboard_stick({"up", "left"}) == (-0.5, 1)  # gentle curve
    assert keyboard_stick({"right"}) == (1, 0)


class Rig:
    def __init__(self, cards, settings=None):
        self.cards = cards
        self.sent = []
        self.drive = DriveController(
            lambda cid, v, ack: self.sent.append((cid, v, ack)), self.cards.get
        )
        self.drive.configure(settings or DriveSettings(speed=100), cards)
        self.drive.set_enabled(True)


def test_keyboard_drives_motors_and_stops_on_release():
    rig = Rig(motors("M1", "M2"))
    d = rig.drive
    assert d.key_event("up", True)
    assert rig.sent == [("M1", 255, True), ("M2", 255, True)]
    d.key_event("right", True)  # curve right: the right wheel slows, M1 is not resent
    assert rig.sent[2:] == [("M2", 85, True)]
    assert d.sent == {"M1": 255, "M2": 85}
    d.key_event("up", False)
    d.key_event("right", False)
    assert rig.sent[-2:] == [("M1", 0, True), ("M2", 0, True)]
    assert not d.active

    # Idle: nothing more is sent, so sliders can be used.
    count = len(rig.sent)
    d.stop()
    d.tick()
    assert len(rig.sent) == count


def test_speed_and_joystick_target():
    cards = {"J1": Card("J1", CardType.JOYSTICK)}
    rig = Rig(cards, DriveSettings(speed=50))
    rig.drive.key_event("up", True)
    rig.drive.key_event("left", True)
    assert rig.sent[-1] == ("J1", "-25,50", True)
    rig.drive.stop()
    assert rig.sent[-1] == ("J1", "0,0", True)


def test_ignored_when_disabled_or_off():
    rig = Rig(motors("M1", "M2"), DriveSettings(keyboard=False))
    assert not rig.drive.key_event("up", True)
    rig = Rig(motors("M1", "M2"))
    rig.drive.set_enabled(False)
    assert not rig.drive.key_event("up", True)
    assert rig.sent == []


def test_disabling_mid_drive_stops_the_robot():
    rig = Rig(motors("M1", "M2"))
    rig.drive.key_event("up", True)
    rig.drive.set_enabled(False)  # e.g. edit mode
    assert rig.sent[-2:] == [("M1", 0, True), ("M2", 0, True)]
    assert rig.drive.keys == set()
    # The key's release later is harmless.
    rig.drive.key_event("up", False)
    assert rig.sent[-1] == ("M2", 0, True)


def test_changing_target_lets_go():
    cards = motors("M1", "M2", "M3")
    rig = Rig(cards)
    rig.drive.key_event("up", True)
    rig.drive.configure(DriveSettings(target="motors", left="M3", right="M2", speed=100), cards)
    assert ("M1", 0, True) in rig.sent and not rig.drive.keys


def test_gamepad_streams_without_ack_and_stops_with_ack():
    rig = Rig(motors("M1", "M2"))
    d = rig.drive
    d.set_gamepad(0.0, 0.5)
    assert rig.sent == [("M1", 128, False), ("M2", 128, False)]
    d.set_gamepad(0.0, 0.5)  # unchanged: nothing new
    assert len(rig.sent) == 2
    assert d._timer.isActive()
    d.set_gamepad(0.0, 0.0)
    assert rig.sent[-2:] == [("M1", 0, True), ("M2", 0, True)]
    assert not d._timer.isActive()


def test_keyboard_wins_over_gamepad():
    rig = Rig(motors("M1", "M2"))
    rig.drive.set_gamepad(0.0, -1.0)
    rig.drive.key_event("up", True)
    assert rig.drive.sent == {"M1": 255, "M2": 255}
    rig.drive.key_event("up", False)
    assert rig.drive.sent == {"M1": -255, "M2": -255}  # back to the gamepad


@pytest.mark.parametrize(
    ("raw", "shaped"),
    [(0.1, 0.0), (-0.14, 0.0), (1.0, 1.0), (-1.0, -1.0), (0.575, 0.5), (0.16, 0.0)],
)
def test_shape_axis(raw, shaped):
    assert shape_axis(raw) == pytest.approx(shaped)


class FakePad:
    def __init__(self):
        self.state = None

    def poll(self):
        return self.state

    def close(self):
        pass


def test_gamepad_poller():
    pad = FakePad()
    poller = GamepadPoller(pad)
    moves, estops, names = [], [], []
    poller.stickMoved.connect(lambda x, y: moves.append((x, y)))
    poller.estopPressed.connect(lambda: estops.append(1))
    poller.connectedChanged.connect(names.append)

    poller.poll()
    assert moves == [] and names == []

    pad.state = PadState("Pad", 0.0, 1.0)
    poller.poll()
    assert names == ["Pad"] and moves == [(0.0, 1.0)]
    poller.poll()
    assert len(moves) == 1  # only on change

    pad.state = PadState("Pad", 0.0, 1.0, frozenset({1}))
    poller.poll()
    poller.poll()  # held: one E-stop, not one per poll
    assert estops == [1]

    pad.state = None  # unplugged
    poller.poll()
    assert names == ["Pad", ""] and moves[-1] == (0.0, 0.0)


def test_gamepad_poller_survives_a_broken_backend():
    class Broken(FakePad):
        def poll(self):
            raise RuntimeError("boom")

    poller = GamepadPoller(Broken())
    poller.poll()
    assert poller.xy == (0.0, 0.0)
