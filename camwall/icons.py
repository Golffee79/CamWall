"""Small, self-contained vector icon system for CamWall.

Consistent 24px outline icons; rendered locally with QtSvg, no emoji,
platform icon theme, network access or bundled font dependencies.
"""
from __future__ import annotations

from functools import lru_cache

from PyQt6.QtCore import QByteArray, Qt, QSize
from PyQt6.QtGui import QIcon, QPixmap, QPainter
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QPushButton

# Minimal original 24x24 strokes with rounded joins.
_PATHS = {
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7h.01"/>',
    "warning": '<path d="M12 3 22 20H2Z M12 9v4M12 16h.01"/>',
    "help": '<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 4 3c-1 .5-1 1-1 2M12 17h.01"/>',
    "download": '<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    "upload": '<path d="M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5"/>',
    "eye": '<path d="M2.5 12s3.6-5.7 9.5-5.7 9.5 5.7 9.5 5.7-3.6 5.7-9.5 5.7S2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="3"/>',
    "eye-off": '<path d="M3 3l18 18M9.5 6.8a11 11 0 0 1 2.5-.3c6 0 9.5 5.5 9.5 5.5a16 16 0 0 1-3.2 3.7M6.2 8.3C3.9 10 2.5 12 2.5 12s3.5 5.5 9.5 5.5c.9 0 1.7-.1 2.5-.4M10 10a3 3 0 0 0 4 4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "select": '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="m7 12 3 3 7-7"/>',
    "check": '<path d="m5 12 4.5 4.5L19 7"/>',
    "undo": '<path d="M9 5 4 10l5 5M4 10h10a6 6 0 0 1 6 6v3"/>',
    "redo": '<path d="m15 5 5 5-5 5m5-5H10a6 6 0 0 0-6 6v3"/>',
    "save": '<path d="M4 3h13l3 3v15H4zM8 3v6h8V3M7 21v-8h10v8"/>',
    "x": '<path d="M5 5l14 14M19 5 5 19"/>',
    "edit": '<path d="m4 16-.5 4.5L8 20l11-11-4-4L4 16ZM13.5 6.5l4 4"/>',
    "pencil-off": '<path d="M3 3l18 18M10 10l-6 6-.5 4.5L8 20l6-6M12.5 7.5 15 5l4 4-2.5 2.5M13.5 6.5l4 4"/>',
    "trash": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 10v7M14 10v7"/>',
    "ellipsis": '<circle cx="5" cy="12" r="1.1"/><circle cx="12" cy="12" r="1.1"/><circle cx="19" cy="12" r="1.1"/>',
    "grip": '<path d="M9 5h.01M15 5h.01M9 12h.01M15 12h.01M9 19h.01M15 19h.01" stroke-width="3"/>',
    "playlist": '<path d="M4 5h16M4 10h12M4 15h7M4 20h7M16 14l5 3-5 3Z"/>',
    "play": '<path d="M8 5v14l11-7Z"/>',
    "link": '<path d="M10 13.5a5 5 0 0 0 7 .1l2.2-2.2a5 5 0 0 0-7-7L10.9 5.7"/><path d="M14 10.5a5 5 0 0 0-7-.1l-2.2 2.2a5 5 0 0 0 7 7l1.3-1.3"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "exit-fullscreen": '<path d="M3 8h5V3M16 3v5h5M3 16h5v5M16 21v-5h5"/>',
    "fullscreen": '<path d="M8 3H3v5M16 3h5v5M3 16v5h5M21 16v5h-5"/>',
    "chevron-left": '<path d="m15 5-7 7 7 7"/>',
    "chevron-right": '<path d="m9 5 7 7-7 7"/>',
    "chevrons-collapse": '<path d="m6 4 6 6 6-6M6 20l6-6 6 6"/>',
    "chevrons-expand": '<path d="m6 9 6-6 6 6M6 15l6 6 6-6"/>',
    "chevron-down": '<path d="m5 9 7 7 7-7"/>',
    "grid": '<rect x="3" y="3" width="8" height="8" rx="1.2"/><rect x="13" y="3" width="8" height="8" rx="1.2"/><rect x="3" y="13" width="8" height="8" rx="1.2"/><rect x="13" y="13" width="8" height="8" rx="1.2"/>',
    "monitor": '<rect x="3" y="4" width="18" height="14" rx="2"/><path d="M8 21h8M12 18v3"/>',
    "camera": '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="m16 10 5-3v10l-5-3"/>',
    "server": '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01M11 7.5h6M11 16.5h6"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 6.5V12l3.7 2.3"/>',
    "arrow-right": '<path d="m13 5 7 7-7 7M4 12h16"/>',
    "chevron-up": '<path d="m5 15 7-7 7 7"/>',
    "arrow-left": '<path d="m11 5-7 7 7 7M4 12h16"/>',
    "panel-collapse": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M16 9l-3 3 3 3"/>',
    "panel-expand": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M13 9l3 3-3 3"/>',
}


@lru_cache(maxsize=128)
def vector_icon(name: str, color: str = "#DCEAF3", size: int = 20) -> QIcon:
    if name not in _PATHS:
        raise ValueError(f"Unknown CamWall icon: {name}")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">'
        f'{_PATHS[name]}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def set_button_icon(
    button: QPushButton, name: str, *,
    color: str = "#DCEAF3", size: int = 18
) -> QPushButton:
    button.setIcon(vector_icon(name, color, size))
    button.setIconSize(QSize(size, size))
    return button


# Original CamWall mark: a four-tile monitor with an active camera lens.
# Embedded vector keeps the runtime icon independent of installation paths.
APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect x="2" y="2" width="60" height="60" rx="14" fill="#101D2B"/>
<rect x="5" y="5" width="54" height="54" rx="11" fill="none" stroke="#36566C" stroke-width="2"/>
<g fill="#29485C" stroke="#82D4EC" stroke-width="2">
<rect x="13" y="14" width="17" height="17" rx="3"/>
<rect x="34" y="14" width="17" height="17" rx="3"/>
<rect x="13" y="35" width="17" height="15" rx="3"/>
</g>
<rect x="34" y="35" width="17" height="15" rx="3" fill="#82D4EC"/>
<circle cx="42.5" cy="42.5" r="4.5" fill="#101D2B"/>
<circle cx="44" cy="41" r="1.3" fill="#EAF2F7"/>
</svg>"""


@lru_cache(maxsize=1)
def app_icon() -> QIcon:
    """Rasterize the vector at native desktop/taskbar and high-DPI sizes."""
    renderer = QSvgRenderer(QByteArray(APP_ICON_SVG.encode("utf-8")))
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pixmap)
    return icon
