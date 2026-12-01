"""Card grid layout: order, size, titles, hidden cards, inverted motors, edit mode."""

import pytest
from PySide6.QtWidgets import QApplication

from microbithub.core.model import Card, CardType
from microbithub.core.profile import CardLayout, Profile
from microbithub.gui.card_grid import CardGrid
from microbithub.gui.cards.base import grid_size_px


@pytest.fixture(scope="module", autouse=True)
def qapp():
    return QApplication.instance() or QApplication([])


def make_grid(profile=None):
    grid = CardGrid()
    if profile is not None:
        grid.apply_profile(profile)  # before the cards exist, like before connecting
    for card in (
        Card("M1", CardType.MOTOR, 0, label="Left"),
        Card("M2", CardType.MOTOR, 0, label="Right"),
        Card("A1", CardType.ANALOG_IN, 0, label="Light"),
        Card("B1", CardType.BUTTON, 0),
        Card("J1", CardType.JOYSTICK, "0,0"),
    ):
        grid.add_card(card)
    grid.set_live(True)
    return grid


def sent_values(grid):
    sent = []
    grid.valueRequested.connect(lambda cid, v, ack: sent.append((cid, v, ack)))
    return sent


def test_profile_applies_order_size_title_and_hidden():
    grid = make_grid(
        Profile(
            cards=[
                CardLayout(id="A1", cols=3, rows=2),
                CardLayout(id="M2", title="Right wheel"),
                CardLayout(id="B1", hidden=True),
                CardLayout(id="X9"),  # not on this device: kept, not shown
            ]
        )
    )
    assert grid.display_order() == ["A1", "M2", "B1", "M1", "J1"]
    assert grid.widgets["A1"].size().toTuple() == grid_size_px(3, 2)
    assert grid.widgets["M1"].size().toTuple() == grid_size_px(1, 1)
    assert grid.widgets["M2"].title() == "Right wheel (M2)"
    assert grid.widgets["B1"].isHidden()
    # Exported in display order, unknown cards kept at the end.
    assert [c.id for c in grid.profile().cards] == ["A1", "M2", "B1", "M1", "J1", "X9"]


def test_move_resize_rename_hide():
    grid = make_grid()
    changes = []
    grid.layoutChanged.connect(lambda: changes.append(1))

    grid.move_card("J1", "M1")  # before M1
    assert grid.display_order()[:2] == ["J1", "M1"]
    grid.move_card("J1", "A1", after=True)
    assert grid.display_order() == ["M1", "M2", "A1", "J1", "B1"]
    grid.move_card("M1", None)  # to the end
    assert grid.display_order()[-1] == "M1"

    grid.resize_card("M2", 2, 3)
    assert (grid.widgets["M2"].cols, grid.widgets["M2"].rows) == (2, 3)
    grid.resize_card("A1", 2, 1)  # back to its default width: not stored
    assert grid.layout_for("A1").cols is None

    grid.rename_card("M2", "Right wheel")
    assert grid.widgets["M2"].title() == "Right wheel (M2)"
    grid.rename_card("M2", "")
    assert grid.widgets["M2"].title() == "Right (M2)"

    grid.set_hidden("B1", True)
    assert grid.widgets["B1"].isHidden()
    assert len(changes) >= 7

    grid.reset_layout()
    assert grid.display_order() == ["M1", "M2", "A1", "B1", "J1"]
    assert not grid.widgets["B1"].isHidden()


def test_inverted_motor_flips_both_ways():
    grid = make_grid(Profile(cards=[CardLayout(id="M1", invert=True)]))
    sent = sent_values(grid)
    motor = grid.widgets["M1"]

    motor.set_from_user(200)  # user pushes "forwards"
    assert sent[-1] == ("M1", -200, True)  # the device gets the opposite

    grid.update_value(Card("M1", CardType.MOTOR, -150, label="Left"))
    assert motor.slider.value() == 150  # shown in the user's direction

    grid.request_value("M2", 100, False)  # not inverted
    assert sent[-1] == ("M2", 100, False)

    grid.set_inverted("M1", False)
    grid.widgets["M1"].set_from_user(50)
    assert sent[-1] == ("M1", 50, True)


def test_asymmetric_motor_range_flips():
    grid = CardGrid()
    grid.apply_profile(Profile(cards=[CardLayout(id="M1", invert=True)]))
    widget = grid.add_card(Card("M1", CardType.MOTOR, 0, min=-100, max=255))
    assert (widget.slider.minimum(), widget.slider.maximum()) == (-255, 100)


def test_invert_only_applies_to_motors():
    grid = make_grid(Profile(cards=[CardLayout(id="J1", invert=True)]))
    sent = sent_values(grid)
    grid.request_value("J1", "10,20", True)
    assert sent[-1] == ("J1", "10,20", True)


def test_edit_mode_locks_controls_and_shows_hidden_cards():
    grid = make_grid(Profile(cards=[CardLayout(id="B1", hidden=True)]))
    motor = grid.widgets["M1"]
    assert motor.slider.isEnabled()

    grid.set_editing(True)
    assert not motor.slider.isEnabled()
    assert motor.overlay is not None and motor.overlay.isVisibleTo(motor)
    assert not grid.widgets["B1"].isHidden()  # shown (dimmed) while editing
    assert grid.widgets["B1"].overlay.hidden_card

    grid.set_editing(False)
    assert motor.slider.isEnabled()
    assert not motor.overlay.isVisibleTo(motor)
    assert grid.widgets["B1"].isHidden()


def test_entering_edit_mode_releases_held_controls():
    grid = make_grid()
    sent = sent_values(grid)
    button = grid.widgets["B1"]
    button.button.pressed.emit()
    button.button.setDown(True)
    assert sent[-1] == ("B1", 1, True)
    grid.set_editing(True)
    assert sent[-1] == ("B1", 0, True)


def test_read_only_locks_controls():
    grid = make_grid()
    grid.set_read_only(True)
    assert not grid.widgets["M1"].slider.isEnabled()
    grid.set_read_only(False)
    assert grid.widgets["M1"].slider.isEnabled()


def test_overlay_signals_reach_the_grid():
    grid = make_grid()
    grid.set_editing(True)
    m2 = grid.widgets["M2"]
    m2.dropRequested.emit("J1", "M2", False)
    assert grid.display_order()[:3] == ["M1", "J1", "M2"]
    m2.resizeRequested.emit("M2", 3, 1)
    assert m2.cols == 3


def test_card_menu_has_invert_only_for_motors():
    grid = make_grid()
    grid.set_editing(True)
    motor_items = [a.text() for a in grid.card_menu("M1").actions()]
    assert "Invert direction" in motor_items and "Rename…" in motor_items
    assert "Invert direction" not in [a.text() for a in grid.card_menu("A1").actions()]


def test_redeclared_card_keeps_its_layout():
    grid = make_grid(Profile(cards=[CardLayout(id="M1", title="Wheel", cols=2)]))
    widget = grid.add_card(Card("M1", CardType.MOTOR, 0, label="Left"))
    assert widget.title() == "Wheel (M1)" and widget.cols == 2
    grid.clear()
    assert grid.profile().cards[0].title == "Wheel"  # layout survives a reconnect


def test_overlay_mouse_resize_and_double_click_rename(monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QInputDialog

    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Port wheel", True))

    from microbithub.gui.cards.base import CARD_HEIGHT, CARD_SPACING, CARD_WIDTH

    grid = make_grid()
    grid.resize(1200, 800)
    grid.show()
    grid.set_editing(True)
    motor = grid.widgets["M1"]
    overlay = motor.overlay
    renames = []
    motor.renameRequested.connect(renames.append)

    corner = QPoint(overlay.width() - 5, overlay.height() - 5)
    QTest.mousePress(overlay, Qt.MouseButton.LeftButton, pos=corner)
    # Drag the corner to about two columns wide and two rows high.
    target = QPoint(2 * CARD_WIDTH + CARD_SPACING - 20, 2 * CARD_HEIGHT + CARD_SPACING - 20)
    QTest.mouseMove(overlay, target)
    QTest.mouseRelease(overlay, Qt.MouseButton.LeftButton, pos=target)
    assert (motor.cols, motor.rows) == (2, 2)
    assert grid.layout_for("M1").cols == 2 and grid.layout_for("M1").rows == 2

    QTest.mouseDClick(overlay, Qt.MouseButton.LeftButton, pos=QPoint(40, 40))
    assert renames == ["M1"]
    assert motor.title() == "Port wheel (M1)"
    grid.close()
