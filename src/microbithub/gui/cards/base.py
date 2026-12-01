"""Base class shared by all card widgets, and the overlay used to edit the layout."""

from __future__ import annotations

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRect, Qt, QTimer
from PySide6.QtCore import Signal as QtSignal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QDrag,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QMouseEvent,
    QPainter,
    QPalette,
    QPen,
    QPolygonF,
    QResizeEvent,
)
from PySide6.QtWidgets import QApplication, QGroupBox, QSizePolicy, QWidget

from ...core.model import Card, Scalar
from ...core.profile import MAX_COLS, MAX_ROWS

#: Size of one grid unit in pixels, and the gap between cards.
CARD_WIDTH = 230
CARD_HEIGHT = 150
CARD_SPACING = 10
WIDE_CARD_WIDTH = CARD_WIDTH * 2 + CARD_SPACING

#: Minimum time between two streamed values while a slider is dragged.
STREAM_INTERVAL_MS = 50

#: Drag-and-drop payload: the dragged card's ID.
CARD_MIME = "application/x-microbithub-card"


def grid_size_px(cols: int, rows: int) -> tuple[int, int]:
    return (
        cols * CARD_WIDTH + (cols - 1) * CARD_SPACING,
        rows * CARD_HEIGHT + (rows - 1) * CARD_SPACING,
    )


class CardWidget(QGroupBox):
    """One dashboard card.

    Subclasses build their controls in ``__init__`` and implement
    :meth:`show_value`. Controls that send values to the micro:bit go in
    :attr:`inputs`, so they can be disabled while disconnected.

    Sending:
        * :meth:`commit` sends a final value and waits for the device's ACK.
        * :meth:`stream` sends quickly without an ACK (slider drags). It is
          throttled to one line per ``STREAM_INTERVAL_MS``, and the most recent
          value is always sent.

    While the user is interacting (:attr:`user_active`), values coming back
    from the device are not shown, so a slider does not jump under the mouse.
    The latest one is applied when the interaction ends.

    Controls are enabled only while the card is *live* (connected) and not
    *locked* (layout edit mode, or a replay).
    """

    #: card_id, value, wait_ack
    valueRequested = QtSignal(str, object, bool)
    # Edit mode (emitted by the overlay): handled by the grid.
    menuRequested = QtSignal(str, QPoint)  # card_id, global position
    renameRequested = QtSignal(str)
    resizeRequested = QtSignal(str, int, int)  # card_id, cols, rows
    dropRequested = QtSignal(str, str, bool)  # dragged id, target id, after target

    wide = False

    def __init__(self, card: Card, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.card = card
        self.card_id = card.id
        self.inputs: list[QWidget] = []
        self.user_active = False
        self.live = False
        self.locked = False
        self._deferred: Card | None = None
        self._pending: Scalar | None = None
        self.overlay: EditOverlay | None = None

        self._throttle = QTimer(self)
        self._throttle.setSingleShot(True)
        self._throttle.setInterval(STREAM_INTERVAL_MS)
        self._throttle.timeout.connect(self._on_throttle)

        self.setObjectName(f"card_{card.id}")
        self.setTitle(self.title_text(card))
        self.setToolTip(f"{card.id} · {card.type.value}")
        self.cols, self.rows = self.default_cols, 1
        self.set_grid_size(self.cols, self.rows)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    # ---------------------------------------------------------------- display

    @property
    def default_cols(self) -> int:
        return 2 if self.wide else 1

    @staticmethod
    def title_text(card: Card) -> str:
        title = f"{card.label} ({card.id})" if card.label else card.id
        if card.port and card.port != card.id:
            kind = "pin" if card.port.startswith("P") else "port"
            title += f" · {kind} {card.port}"
        return title

    def set_grid_size(self, cols: int, rows: int) -> None:
        self.cols = max(1, min(MAX_COLS, cols))
        self.rows = max(1, min(MAX_ROWS, rows))
        self.setFixedSize(*grid_size_px(self.cols, self.rows))

    def update_card(self, card: Card) -> None:
        """Called by the grid when the device reports a new value."""
        self.card = card
        if self.user_active:
            self._deferred = card
        else:
            self.show_value(card.value)

    def show_value(self, value: Scalar) -> None:
        raise NotImplementedError

    def set_live(self, live: bool) -> None:
        """Enable or disable the controls (disabled while disconnected)."""
        self.live = live
        self._apply_enabled()
        if not live:
            self._throttle.stop()
            self._pending = None
            self.end_interaction()

    def set_locked(self, locked: bool) -> None:
        """Lock the controls (layout edit mode, replays). Releases held controls first."""
        if locked and not self.locked:
            self.release_controls()
        self.locked = locked
        self._apply_enabled()

    def release_controls(self) -> None:
        """Let go of anything the user is holding (overridden by hold-type cards)."""
        self.end_interaction()

    def _apply_enabled(self) -> None:
        for widget in self.inputs:
            widget.setEnabled(self.live and not self.locked)

    # ------------------------------------------------------------- edit mode

    def set_edit_mode(self, editing: bool, *, hidden: bool = False) -> None:
        if editing:
            if self.overlay is None:
                self.overlay = EditOverlay(self)
            self.overlay.hidden_card = hidden
            self.overlay.setGeometry(self.rect())
            self.overlay.show()
            self.overlay.raise_()
            self.overlay.update()
        elif self.overlay is not None:
            self.overlay.hide()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self.overlay is not None:
            self.overlay.setGeometry(self.rect())

    # ---------------------------------------------------------------- sending

    def begin_interaction(self) -> None:
        self.user_active = True

    def end_interaction(self) -> None:
        self.user_active = False
        if self._deferred is not None:
            card, self._deferred = self._deferred, None
            self.show_value(card.value)

    def commit(self, value: Scalar) -> None:
        self._pending = None
        self._throttle.stop()
        self.valueRequested.emit(self.card_id, value, True)

    def stream(self, value: Scalar) -> None:
        self._pending = value
        if not self._throttle.isActive():
            self._flush()

    def _flush(self) -> None:
        value, self._pending = self._pending, None
        if value is not None:
            self.valueRequested.emit(self.card_id, value, False)
            self._throttle.start()

    def _on_throttle(self) -> None:
        self._flush()


class EditOverlay(QWidget):
    """Covers a card in edit mode.

    Drag the card to move it, drag the corner grip to resize it (snaps to grid
    units), double-click to rename, right-click for the other options. It also
    stops clicks from reaching the card's controls while editing.
    """

    GRIP = 20

    def __init__(self, card: CardWidget) -> None:
        super().__init__(card)
        self.card = card
        self.hidden_card = False
        self.drop_side: str | None = None  # "before" / "after" while something hovers
        self._press: QPointF | None = None
        self._resizing = False
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setToolTip("Drag to move · corner to resize · double-click to rename · right-click")

    def _in_grip(self, pos: QPointF) -> bool:
        return pos.x() >= self.width() - self.GRIP and pos.y() >= self.height() - self.GRIP

    # ------------------------------------------------------------------ mouse

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._in_grip(event.position()):
            self._resizing = True
        else:
            self._press = event.position()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._resizing:
            cols = round((pos.x() + CARD_SPACING) / (CARD_WIDTH + CARD_SPACING))
            rows = round((pos.y() + CARD_SPACING) / (CARD_HEIGHT + CARD_SPACING))
            cols, rows = max(1, min(MAX_COLS, cols)), max(1, min(MAX_ROWS, rows))
            if (cols, rows) != (self.card.cols, self.card.rows):
                self.card.resizeRequested.emit(self.card.card_id, cols, rows)
            return
        if self._press is not None:
            if (pos - self._press).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                self._start_drag()
            return
        grip = self._in_grip(pos)
        self.setCursor(Qt.CursorShape.SizeFDiagCursor if grip else Qt.CursorShape.SizeAllCursor)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._press = None
        self._resizing = False

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.card.renameRequested.emit(self.card.card_id)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self.card.menuRequested.emit(self.card.card_id, event.globalPos())

    def _start_drag(self) -> None:
        mime = QMimeData()
        mime.setData(CARD_MIME, self.card.card_id.encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.card.grab().scaledToWidth(min(self.card.width(), 240)))
        drag.setHotSpot(QPoint(20, 20))
        drag.exec(Qt.DropAction.MoveAction)

    # ------------------------------------------------------------------- drop

    @staticmethod
    def dragged_id(event: QDragEnterEvent | QDragMoveEvent | QDropEvent) -> str | None:
        data = event.mimeData()
        if not data.hasFormat(CARD_MIME):
            return None
        return bytes(data.data(CARD_MIME)).decode(errors="replace")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self.dragged_id(event) not in (None, self.card.card_id):
            event.acceptProposedAction()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if self.dragged_id(event) in (None, self.card.card_id):
            return
        side = "after" if event.position().x() > self.width() / 2 else "before"
        if side != self.drop_side:
            self.drop_side = side
            self.update()
        event.acceptProposedAction()

    def dragLeaveEvent(self, _event) -> None:
        self.drop_side = None
        self.update()

    def dropEvent(self, event: QDropEvent) -> None:
        dragged = self.dragged_id(event)
        after = event.position().x() > self.width() / 2
        self.drop_side = None
        self.update()
        if dragged and dragged != self.card.card_id:
            event.acceptProposedAction()
            self.card.dropRequested.emit(dragged, self.card.card_id, after)

    # ------------------------------------------------------------------ paint

    def paintEvent(self, _event) -> None:
        pal = self.palette()
        accent = pal.color(QPalette.ColorRole.Highlight)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(1, 1, -2, -2)

        fill = QColor(pal.color(QPalette.ColorRole.Window))
        fill.setAlpha(190 if self.hidden_card else 60)
        p.fillRect(r, fill)
        tint = QColor(accent)
        tint.setAlpha(22)
        p.fillRect(r, tint)

        pen = QPen(accent, 1.5, Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 6, 6)

        # Resize grip: three diagonal lines in the bottom-right corner.
        p.setPen(QPen(accent, 2))
        for i in (5, 10, 15):
            p.drawLine(
                QPointF(r.right() - i, r.bottom() - 2), QPointF(r.right() - 2, r.bottom() - i)
            )

        if self.hidden_card:
            p.setPen(pal.color(QPalette.ColorRole.WindowText))
            font = p.font()
            font.setBold(True)
            p.setFont(font)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "Hidden")

        if self.drop_side is not None:
            x = r.left() + 2 if self.drop_side == "before" else r.right() - 2
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(accent)
            p.drawRect(QRect(int(x) - 2, r.top() + 4, 5, r.height() - 8))
            tri = 7
            y0 = r.top() + 4
            p.drawPolygon(
                QPolygonF([QPointF(x - tri, y0), QPointF(x + tri, y0), QPointF(x, y0 + tri)])
            )
