"""Card grid: one widget per card the device declares, arranged by the layout profile.

The grid owns the layout (order, titles, sizes, hidden cards, inverted motors).
It keeps the layout of cards it has not seen yet, so a profile can be loaded
before connecting, and survives reconnects.

Inverted motors: the widget works in "user" direction and the grid flips the
sign on the way to and from the device, so the card, keyboard and gamepad all
agree on what "forwards" means.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QPoint, Qt
from PySide6.QtCore import Signal as QtSignal
from PySide6.QtGui import QAction, QActionGroup, QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QInputDialog, QLabel, QMenu, QScrollArea, QVBoxLayout, QWidget

from ..core.model import Card, CardType, Scalar, ports_for
from ..core.profile import MAX_COLS, MAX_ROWS, CardLayout, DriveSettings, Profile
from .cards import CardWidget, create_card_widget
from .cards.base import CARD_SPACING, EditOverlay
from .flow_layout import FlowLayout


class _CardsArea(QWidget):
    """Accepts a card dropped on empty space: it moves to the end."""

    droppedAtEnd = QtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if EditOverlay.dragged_id(event):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        dragged = EditOverlay.dragged_id(event)
        if dragged:
            event.acceptProposedAction()
            self.droppedAtEnd.emit(dragged)


class CardGrid(QScrollArea):
    """Scrollable, wrapping grid of card widgets."""

    #: card_id, value, wait_ack (device direction: inverted motors already flipped)
    valueRequested = QtSignal(str, object, bool)
    #: The layout changed (moved, resized, renamed, hidden, inverted, loaded).
    layoutChanged = QtSignal()
    #: card_id, port: the user picked another port in the Wiring menu.
    portRequested = QtSignal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.widgets: dict[str, CardWidget] = {}
        #: The device's cards (values in device direction).
        self.cards: dict[str, Card] = {}
        self._declared: list[str] = []  # declaration order of the current cards
        self._live = False
        self.editing = False
        self.read_only = False

        self.profile_name = ""
        self.drive = DriveSettings()
        #: Layout per card ID, in display order (cards not listed come after).
        self.layouts: dict[str, CardLayout] = {}

        body = QWidget()
        outer = QVBoxLayout(body)
        self.placeholder = QLabel("No device connected.\n\nPick a transport and press Connect.")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setStyleSheet("color: palette(mid); font-size: 16px;")
        outer.addWidget(self.placeholder, 1)

        self._cards_area = _CardsArea()
        self._cards_area.droppedAtEnd.connect(self._on_dropped_at_end)
        self.flow = FlowLayout(self._cards_area, spacing=CARD_SPACING)
        outer.addWidget(self._cards_area)
        outer.addStretch()
        self.setWidget(body)
        self._update_placeholder()

    # ---------------------------------------------------------------- cards

    def clear(self) -> None:
        for widget in self.widgets.values():
            self.flow.removeWidget(widget)
            widget.deleteLater()
        self.widgets.clear()
        self.cards.clear()
        self._declared.clear()
        self._update_placeholder()

    def add_card(self, card: Card) -> CardWidget:
        """Add a card, or replace the widget if the card ID is declared again."""
        self.cards[card.id] = card
        if card.id not in self._declared:
            self._declared.append(card.id)
        old = self.widgets.pop(card.id, None)
        if old is not None:
            self.flow.removeWidget(old)
            old.deleteLater()
        widget = create_card_widget(self.view_card(card))
        widget.valueRequested.connect(self._on_widget_value)
        widget.menuRequested.connect(self._on_menu_requested)
        widget.renameRequested.connect(self.ask_rename)
        widget.resizeRequested.connect(self.resize_card)
        widget.dropRequested.connect(self._on_drop)
        self.widgets[card.id] = widget
        self._apply_layout(widget)
        widget.set_live(self._live)
        widget.set_locked(self.editing or self.read_only)
        self._reflow()
        self._update_placeholder()
        return widget

    def update_value(self, card: Card) -> None:
        widget = self.widgets.get(card.id)
        if widget is not None:
            self.cards[card.id] = card
            widget.update_card(self.view_card(card))

    def set_live(self, live: bool) -> None:
        self._live = live
        for widget in self.widgets.values():
            widget.set_live(live)

    def set_read_only(self, read_only: bool) -> None:
        """Lock every control (used while replaying a recording)."""
        self.read_only = read_only
        self._apply_locks()

    # ------------------------------------------------------------- direction

    def is_inverted(self, card_id: str) -> bool:
        card = self.cards.get(card_id)
        layout = self.layouts.get(card_id)
        return bool(layout and layout.invert and card and card.type is CardType.MOTOR)

    def view_card(self, card: Card) -> Card:
        """The card as the widget shows it: custom title, flipped if inverted."""
        layout = self.layouts.get(card.id)
        label = layout.title if layout and layout.title else card.label
        if self.is_inverted(card.id) and isinstance(card.value, int):
            lo = -card.max if card.max is not None else None
            hi = -card.min if card.min is not None else None
            return Card(card.id, card.type, -card.value, lo, hi, label, card.port)
        if label == card.label:
            return card
        return replace(card, label=label)

    def request_value(self, card_id: str, value: Scalar, wait_ack: bool) -> None:
        """Send a value given in user direction (used by cards and driving)."""
        if self.is_inverted(card_id) and isinstance(value, int):
            value = -value
        self.valueRequested.emit(card_id, value, wait_ack)

    def _on_widget_value(self, card_id: str, value: object, wait_ack: bool) -> None:
        self.request_value(card_id, value, wait_ack)  # type: ignore[arg-type]

    # ---------------------------------------------------------------- layout

    def layout_for(self, card_id: str) -> CardLayout:
        layout = self.layouts.get(card_id)
        if layout is None:
            layout = self.layouts[card_id] = CardLayout(id=card_id)
        return layout

    def display_order(self) -> list[str]:
        """Current card IDs in the order they are shown."""
        listed = [cid for cid in self.layouts if cid in self.widgets]
        rest = [cid for cid in self._declared if cid not in self.layouts and cid in self.widgets]
        return listed + rest

    def move_card(self, card_id: str, target_id: str | None, *, after: bool = False) -> None:
        """Move ``card_id`` before (or after) ``target_id``; ``None`` = to the end."""
        if card_id == target_id or card_id not in self.widgets:
            return
        order = [cid for cid in self.display_order() if cid != card_id]
        if target_id in order:
            index = order.index(target_id) + (1 if after else 0)
        else:
            index = len(order)
        order.insert(index, card_id)
        # Rebuild the layout dict in the new order; keep layouts of absent cards at the end.
        new = {cid: self.layout_for(cid) for cid in order}
        for cid, layout in self.layouts.items():
            new.setdefault(cid, layout)
        self.layouts = new
        self._reflow()
        self.layoutChanged.emit()

    def resize_card(self, card_id: str, cols: int, rows: int) -> None:
        widget = self.widgets.get(card_id)
        if widget is None:
            return
        cols, rows = max(1, min(MAX_COLS, cols)), max(1, min(MAX_ROWS, rows))
        layout = self.layout_for(card_id)
        layout.cols = None if cols == widget.default_cols else cols
        layout.rows = rows
        widget.set_grid_size(cols, rows)
        self.flow.invalidate()
        self._cards_area.updateGeometry()
        self.layoutChanged.emit()

    def rename_card(self, card_id: str, title: str | None) -> None:
        layout = self.layout_for(card_id)
        layout.title = title  # validator strips; "" -> None
        card = self.cards.get(card_id)
        widget = self.widgets.get(card_id)
        if card is not None and widget is not None:
            view = self.view_card(card)
            widget.card = view
            widget.setTitle(CardWidget.title_text(view))
        self.layoutChanged.emit()

    def set_hidden(self, card_id: str, hidden: bool) -> None:
        self.layout_for(card_id).hidden = hidden
        widget = self.widgets.get(card_id)
        if widget is not None:
            self._apply_layout(widget)
            self.flow.invalidate()
        self.layoutChanged.emit()

    def set_inverted(self, card_id: str, inverted: bool) -> None:
        self.layout_for(card_id).invert = inverted
        card = self.cards.get(card_id)
        if card is not None:
            self.add_card(card)  # rebuild: the slider range flips
        self.layoutChanged.emit()

    def update_port(self, card: Card) -> None:
        """The micro:bit reported the card's port: refresh its title."""
        widget = self.widgets.get(card.id)
        if widget is None:
            return
        self.cards[card.id] = card
        view = self.view_card(card)
        widget.card = view
        widget.setTitle(CardWidget.title_text(view))
        widget.setToolTip(
            f"{card.id} · {card.type.value}" + (f" · wired to {card.port}" if card.port else "")
        )

    def reset_card(self, card_id: str) -> None:
        if card_id in self.layouts:
            # Keep its place in the order and its wiring (hardware), drop the rest.
            self.layouts[card_id] = CardLayout(id=card_id, port=self.layouts[card_id].port)
        card = self.cards.get(card_id)
        if card is not None:
            self.add_card(card)
        self.layoutChanged.emit()

    def ask_rename(self, card_id: str) -> None:
        card = self.cards.get(card_id)
        if card is None:
            return
        current = self.layout_for(card_id).title or card.label
        title, ok = QInputDialog.getText(
            self,
            "Rename card",
            f"Title for {card_id} (empty = the micro:bit's label):",
            text=current,
        )
        if ok:
            self.rename_card(card_id, title.strip() or None)

    # -------------------------------------------------------------- profiles

    def profile(self) -> Profile:
        """The current layout as a profile (cards in display order)."""
        order = self.display_order()
        cards = [self.layout_for(cid) for cid in order]
        cards += [layout for cid, layout in self.layouts.items() if cid not in order]
        return Profile(
            name=self.profile_name,
            cards=[c.model_copy() for c in cards],
            drive=self.drive.model_copy(),
        )

    def apply_profile(self, profile: Profile) -> None:
        self.profile_name = profile.name
        self.drive = profile.drive.model_copy()
        self.layouts = {c.id: c.model_copy() for c in profile.cards}
        for card in list(self.cards.values()):
            self.add_card(card)  # titles and inversion need a rebuild
        self._reflow()
        self.layoutChanged.emit()

    def reset_layout(self) -> None:
        """Back to the micro:bit's order and looks. The wiring is kept: it is hardware."""
        wiring = [CardLayout(id=c.id, port=c.port) for c in self.layouts.values() if c.port]
        self.apply_profile(Profile(drive=self.drive, cards=wiring))

    # ------------------------------------------------------------- edit mode

    def set_editing(self, editing: bool) -> None:
        self.editing = editing
        self._apply_locks()
        for widget in self.widgets.values():
            self._apply_layout(widget)
        self.flow.invalidate()

    def _apply_locks(self) -> None:
        for widget in self.widgets.values():
            widget.set_locked(self.editing or self.read_only)

    def _apply_layout(self, widget: CardWidget) -> None:
        layout = self.layouts.get(widget.card_id)
        cols = layout.cols if layout and layout.cols else widget.default_cols
        rows = layout.rows if layout else 1
        if (cols, rows) != (widget.cols, widget.rows):
            widget.set_grid_size(cols, rows)
        hidden = bool(layout and layout.hidden)
        widget.setVisible(self.editing or not hidden)
        widget.set_edit_mode(self.editing, hidden=hidden)

    def _on_drop(self, dragged: str, target: str, after: bool) -> None:
        self.move_card(dragged, target, after=after)

    def _on_dropped_at_end(self, dragged: str) -> None:
        self.move_card(dragged, None)

    def _on_menu_requested(self, card_id: str, pos: QPoint) -> None:
        self.card_menu(card_id).exec(pos)

    def card_menu(self, card_id: str) -> QMenu:
        """The right-click menu of a card in edit mode."""
        menu = QMenu(self)
        layout = self.layout_for(card_id)
        widget = self.widgets[card_id]

        menu.addAction("Rename…", lambda: self.ask_rename(card_id))

        size_menu = menu.addMenu("Size")
        group = QActionGroup(size_menu)
        for rows in range(1, MAX_ROWS + 1):
            for cols in range(1, MAX_COLS + 1):
                action = QAction(f"{cols} × {rows}", size_menu, checkable=True)
                action.setChecked((cols, rows) == (widget.cols, widget.rows))
                action.setData((cols, rows))
                group.addAction(action)
                size_menu.addAction(action)
        group.triggered.connect(lambda a: self.resize_card(card_id, *a.data()))

        card = self.cards.get(card_id)
        if card is not None and card.type is CardType.MOTOR:
            invert = menu.addAction("Invert direction")
            invert.setCheckable(True)
            invert.setChecked(layout.invert)
            invert.setToolTip("For a motor wired the other way round: forwards becomes backwards")
            invert.toggled.connect(lambda on: self.set_inverted(card_id, on))

        self._add_wiring_menu(menu, card_id)

        hide = menu.addAction("Hide in run mode")
        hide.setCheckable(True)
        hide.setChecked(layout.hidden)
        hide.toggled.connect(lambda on: self.set_hidden(card_id, on))

        menu.addSeparator()
        menu.addAction("Reset this card", lambda: self.reset_card(card_id))
        return menu

    def _add_wiring_menu(self, menu: QMenu, card_id: str) -> None:
        card = self.cards.get(card_id)
        ports = ports_for(card.type) if card is not None else ()
        if not ports:
            return
        if not self._live or not card.port:
            why = "connect first" if not self._live else "not wired to a pin on the micro:bit"
            menu.addAction(f"Wiring ({why})").setEnabled(False)
            return
        wiring = menu.addMenu(f"Wiring: {card.port}")
        wiring.setToolTip("Which Motion:bit port or micro:bit pin this card uses")
        users = {c.port: c for c in self.cards.values() if c.port and c.id != card_id}
        group = QActionGroup(wiring)
        for port in ports:
            text = port
            enabled = True
            other = users.get(port)
            if other is not None:
                name = self.view_card(other).label or other.id
                if card.port in ports_for(other.type):
                    text += f"  (swap with {name})"
                else:
                    text += f"  (used by {name})"
                    enabled = False
            action = QAction(text, wiring)
            action.setCheckable(True)
            action.setChecked(port == card.port)
            action.setEnabled(enabled)
            action.setData(port)
            group.addAction(action)
            wiring.addAction(action)
        group.triggered.connect(
            lambda a: a.data() != card.port and self.portRequested.emit(card_id, a.data())
        )

    # -------------------------------------------------------------- internals

    def _reflow(self) -> None:
        """Put the widgets into the flow layout in display order."""
        while self.flow.count():
            self.flow.takeAt(0)
        for cid in self.display_order():
            self.flow.insert_widget(self.flow.count(), self.widgets[cid])
        self.flow.invalidate()

    def _update_placeholder(self) -> None:
        self.placeholder.setVisible(not self.widgets)
