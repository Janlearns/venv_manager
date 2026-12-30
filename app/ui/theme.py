"""Dark-first (with full Light mode) Qt Style Sheet tokens designed for high contrast and clarity."""

from __future__ import annotations

DARK_PALETTE = {
    "bg_base": "#0F1218",
    "bg_sidebar": "#131720",
    "bg_surface": "#181E29",
    "bg_elevated": "#202838",
    "bg_input": "#12161F",
    "border": "#2A3446",
    "border_subtle": "#1F2735",
    "text_primary": "#F1F5F9",
    "text_secondary": "#94A3B8",
    "text_muted": "#7C8BA1",
    "accent": "#3B82F6",
    "accent_hover": "#2563EB",
    "accent_soft": "#1B2A47",
    "danger": "#EF4444",
    "danger_hover": "#DC2626",
    "danger_soft": "#3B181E",
    "success": "#10B981",
    "success_soft": "#103229",
    "warning": "#F59E0B",
    "warning_soft": "#3B2B10",
    "info": "#38BDF8",
    "info_soft": "#123042",
    "unknown": "#94A3B8",
    "unknown_soft": "#242C3A",
    "selection": "#1E3A5F",
}

LIGHT_PALETTE = {
    "bg_base": "#F8FAFC",
    "bg_sidebar": "#EFF3F8",
    "bg_surface": "#FFFFFF",
    "bg_elevated": "#F1F5F9",
    "bg_input": "#FFFFFF",
    "border": "#CBD5E1",
    "border_subtle": "#E2E8F0",
    "text_primary": "#0F172A",
    "text_secondary": "#475569",
    "text_muted": "#64748B",
    "accent": "#2563EB",
    "accent_hover": "#1D4ED8",
    "accent_soft": "#DBEAFE",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
    "danger_soft": "#FEE2E2",
    "success": "#059669",
    "success_soft": "#D1FAE5",
    "warning": "#B45309",
    "warning_soft": "#FEF3C7",
    "info": "#0284C7",
    "info_soft": "#E0F2FE",
    "unknown": "#475569",
    "unknown_soft": "#E2E8F0",
    "selection": "#DBEAFE",
}


def get_palette(theme: str = "dark") -> dict[str, str]:
    return LIGHT_PALETTE if theme == "light" else DARK_PALETTE


def build_stylesheet(theme: str = "dark") -> str:
    """Return the complete QSS stylesheet for dark or light mode."""
    p = get_palette(theme)
    return f"""
    QMainWindow, QDialog {{
        background-color: {p['bg_base']};
        color: {p['text_primary']};
        font-family: "Segoe UI", sans-serif;
        font-size: 13px;
    }}

    QWidget {{
        color: {p['text_primary']};
        font-family: "Segoe UI", sans-serif;
    }}

    QFrame#Sidebar {{
        background-color: {p['bg_sidebar']};
        border-right: 1px solid {p['border']};
    }}

    QLabel#BrandTitle {{
        font-size: 16px;
        font-weight: 700;
        color: {p['text_primary']};
    }}

    QLabel#BrandSubtitle {{
        font-size: 11px;
        color: {p['text_secondary']};
    }}

    QLabel#PageTitle {{
        font-size: 20px;
        font-weight: 700;
        color: {p['text_primary']};
    }}

    QLabel#PageSubtitle {{
        font-size: 13px;
        color: {p['text_secondary']};
    }}

    QLabel#SectionHeading {{
        font-size: 14px;
        font-weight: 600;
        color: {p['text_primary']};
    }}

    QLabel#MetricValue {{
        font-size: 24px;
        font-weight: 700;
        color: {p['text_primary']};
    }}

    QLabel#MetricLabel {{
        font-size: 12px;
        color: {p['text_secondary']};
    }}

    QLabel#MonoPath {{
        font-family: "Consolas", "Cascadia Mono", monospace;
        font-size: 12px;
        color: {p['text_primary']};
    }}

    QFrame#Card {{
        background-color: {p['bg_surface']};
        border: 1px solid {p['border']};
        border-radius: 10px;
    }}

    QFrame#AlertCard {{
        background-color: {p['warning_soft']};
        border: 1px solid {p['warning']};
        border-radius: 8px;
    }}

    QFrame#DangerCard {{
        background-color: {p['danger_soft']};
        border: 1px solid {p['danger']};
        border-radius: 8px;
    }}

    QPushButton#NavButton {{
        background-color: transparent;
        color: {p['text_secondary']};
        border: none;
        border-radius: 8px;
        padding: 10px 14px;
        text-align: left;
        font-size: 13px;
        font-weight: 500;
    }}

    QPushButton#NavButton:hover {{
        background-color: {p['bg_elevated']};
        color: {p['text_primary']};
    }}

    QPushButton#NavButton[active="true"] {{
        background-color: {p['accent_soft']};
        color: {p['accent']};
        font-weight: 700;
    }}

    QPushButton#NavButton:focus {{
        border: 2px solid {p['accent']};
    }}

    QPushButton {{
        background-color: {p['bg_elevated']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        border-radius: 7px;
        padding: 7px 14px;
        font-weight: 600;
        min-height: 20px;
    }}

    QPushButton:hover {{
        background-color: {p['border']};
    }}

    QPushButton:focus {{
        border: 2px solid {p['accent']};
    }}

    QPushButton:disabled {{
        color: {p['text_muted']};
        background-color: {p['bg_surface']};
        border-color: {p['border_subtle']};
    }}

    QPushButton#PrimaryButton {{
        background-color: {p['accent']};
        color: #FFFFFF;
        border: 1px solid {p['accent']};
    }}

    QPushButton#PrimaryButton:hover {{
        background-color: {p['accent_hover']};
    }}

    QPushButton#DangerButton {{
        background-color: {p['danger']};
        color: #FFFFFF;
        border: 1px solid {p['danger']};
    }}

    QPushButton#DangerButton:hover {{
        background-color: {p['danger_hover']};
    }}

    QPushButton#DangerButton:disabled {{
        background-color: {p['bg_elevated']};
        color: {p['text_muted']};
        border-color: {p['border']};
    }}

    QLineEdit, QComboBox, QSpinBox, QListWidget, QPlainTextEdit {{
        background-color: {p['bg_input']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        border-radius: 7px;
        padding: 6px 10px;
        selection-background-color: {p['selection']};
    }}

    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QListWidget:focus {{
        border: 2px solid {p['accent']};
    }}

    QComboBox::drop-down {{
        border: none;
        width: 24px;
    }}

    QComboBox QAbstractItemView {{
        background-color: {p['bg_surface']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        selection-background-color: {p['selection']};
    }}

    QTableWidget {{
        background-color: {p['bg_surface']};
        alternate-background-color: {p['bg_base']};
        color: {p['text_primary']};
        gridline-color: {p['border_subtle']};
        border: 1px solid {p['border']};
        border-radius: 8px;
        selection-background-color: {p['selection']};
        selection-color: {p['text_primary']};
    }}

    QHeaderView::section {{
        background-color: {p['bg_elevated']};
        color: {p['text_secondary']};
        border: none;
        border-bottom: 1px solid {p['border']};
        padding: 8px 10px;
        font-weight: 600;
        font-size: 12px;
        text-align: left;
    }}

    QTableWidget::item {{
        padding: 6px 8px;
    }}

    QProgressBar {{
        background-color: {p['bg_elevated']};
        border: 1px solid {p['border']};
        border-radius: 5px;
        text-align: center;
        color: {p['text_primary']};
        height: 14px;
    }}

    QProgressBar::chunk {{
        background-color: {p['accent']};
        border-radius: 4px;
    }}

    QCheckBox {{
        spacing: 8px;
        color: {p['text_primary']};
    }}

    QCheckBox::indicator {{
        width: 17px;
        height: 17px;
        border-radius: 4px;
        border: 1px solid {p['border']};
        background-color: {p['bg_input']};
    }}

    QCheckBox::indicator:checked {{
        background-color: {p['accent']};
        border-color: {p['accent']};
    }}

    QScrollArea {{
        border: none;
        background-color: {p['bg_base']};
    }}

    QWidget#ScrollContent {{
        background-color: {p['bg_base']};
    }}

    QWidget#CellWrapper {{
        background-color: transparent;
    }}

    QStatusBar {{
        background-color: {p['bg_sidebar']};
        color: {p['text_secondary']};
        border-top: 1px solid {p['border']};
        font-size: 12px;
    }}

    QMenu {{
        background-color: {p['bg_surface']};
        color: {p['text_primary']};
        border: 1px solid {p['border']};
        padding: 4px;
    }}

    QMenu::item {{
        padding: 6px 20px;
        border-radius: 5px;
    }}

    QMenu::item:selected {{
        background-color: {p['accent_soft']};
        color: {p['accent']};
    }}
    """
