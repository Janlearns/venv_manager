"""Programmatic icon renderer and .ico asset generator for tray, window, and PyInstaller."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from app.config import get_app_data_dir


def render_app_pixmap(size: int = 64) -> QPixmap:
    """Render a crisp geometric shield + V emblem representing Venv Manager."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    pad = size * 0.08
    rect = QRectF(pad, pad, size - 2 * pad, size - 2 * pad)

    # Rounded dark slate container
    bg_path = QPainterPath()
    bg_path.addRoundedRect(rect, size * 0.22, size * 0.22)
    painter.fillPath(bg_path, QColor("#131A26"))

    # Crisp accent border
    border_pen = QPen(QColor("#3B82F6"), max(1.5, size * 0.055))
    painter.setPen(border_pen)
    painter.drawPath(bg_path)

    # Geometric 'V' guardian chevron
    v_pen = QPen(QColor("#F1F5F9"), max(2.2, size * 0.105))
    v_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    v_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(v_pen)

    p1 = QPointF(size * 0.28, size * 0.31)
    p2 = QPointF(size * 0.50, size * 0.70)
    p3 = QPointF(size * 0.72, size * 0.31)
    painter.drawPolyline([p1, p2, p3])

    # Active emerald guardian status dot at top-right inside badge
    dot_r = size * 0.09
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#10B981"))
    painter.drawEllipse(QPointF(size * 0.74, size * 0.25), dot_r, dot_r)

    painter.end()
    return pixmap


def create_app_icon() -> QIcon:
    """Create a multi-resolution QIcon for high-DPI Windows taskbar and system tray."""
    icon = QIcon()
    for sz in (16, 24, 32, 48, 64, 128):
        icon.addPixmap(render_app_pixmap(sz))
    return icon


def ensure_app_icon_file(target_path: Optional[Path] = None) -> Optional[Path]:
    """Export a PNG icon file to AppData (or custom target) for Toast Notification IconUri."""
    dest = target_path or (get_app_data_dir() / "venv_manager_icon.png")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        pixmap = render_app_pixmap(128)
        if pixmap.save(str(dest), "PNG"):
            return dest
    except Exception:
        pass
    return None
