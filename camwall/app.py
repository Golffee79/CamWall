"""CamWall: native Python desktop CCTV viewer.

NVR-only live preview and simple first-run NVR onboarding.
Session-local credentials, no recording, and no device writes.
"""
from __future__ import annotations

import math
import os
import sys
import time
from dataclasses import dataclass, replace
from urllib.parse import urlsplit

from PyQt6.QtCore import Qt, QTimer, QEvent, QRectF, QUrl
from PyQt6.QtGui import QCloseEvent, QShortcut, QKeySequence, QPainter, QColor, QDesktopServices
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QDialog, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QPushButton, QSpinBox, QVBoxLayout, QWidget,
    QGridLayout, QStackedWidget, QFrame, QScrollArea, QSizePolicy,
    QCheckBox, QFileDialog, QMenu, QSplitter,
)

from .dialogs import QMessageBox, export_file_recovery
from .controls import ChevronComboBox, ToggleSwitch, SelectionCheckBox
from . import __version__
from .display_names import load_names, save_names, clean_alias
from . import credential_store
from .design import APP_STYLESHEET, RECORDER_ACTION_STYLES, INVENTORY_HOVER, INVENTORY_SELECTED
from .icons import set_button_icon, vector_icon, app_icon
from .dvrip import DVRIPVideoWorker
from .onboarding import AddNVRDialog, NVRSetup
from .local_store import load_profiles, save_profiles
from .ui_preferences import (
    load_grid_preference, save_grid_preference,
    load_auto_connect_preference, save_auto_connect_preference,
    load_verified_hosts, save_verified_hosts,
    load_verified_channels, save_verified_channels,
    load_sidebar_preference, load_sidebar_details, save_sidebar_preference,
    load_last_session, save_last_session,
)
from .pagination import SUPPORTED_LAYOUTS, page_count
from .profiles import (
    CameraEntry, Source, NVRConfig, nvr_source, MAX_CAMERAS,
)
from .video import VideoWorker
from .quality import quality_for_layout, decoder_thread_budget
from .performance import FrameTelemetry, diagnose_frames, FRAME_STALE_SECONDS
from .soak import SoakRecorder
from .wall_widgets import CameraTile, CameraTree, RecorderDropWall
from .layout_store import (
    LayoutLibrary, ViewLayout, camera_key, load_layouts, save_layouts, MAX_PAGES,
)
from .inline_editor import InlinePresetEditor
from .rotation import playlist_views, next_page
from .playlist_dialog import PlaylistDialog
from .inventory_io import (read_excel, write_excel, read_backup, write_backup,
                           current_inventory, merge_inventory)
from .inventory_dialog import confirm_import, backup_passphrase
from .workspace_dialog import ExportDialog, ImportDialog, review_workspace
from .workspace_excel import is_workspace_excel, read_workspace_excel, write_workspace_excel
from .workspace_io import (build_workspace, write_workspace, read_workspace,
                           is_workspace_file, plan_merge, commit_merge, is_encrypted_workspace,
                           read_encrypted_workspace, write_encrypted_workspace)

SPONSORS_URL = "https://github.com/sponsors/Golffee79"

MAX_ACTIVE = 16
MAX_PARALLEL_CONNECTS = 4
MAX_PARALLEL_CONNECTS_PER_NVR = 2
CONNECTION_LAUNCH_INTERVAL_MS = 400
CROSS_HOST_INTERVAL_MS = 150
AUTO_LAUNCH_INTERVAL_MS = 850
CAPACITY_BACKOFF_S = 30.0
ROTATION_INTERVALS_MINUTES = (5, 10, 15, 20, 25, 30)
STALL_SECONDS = 14.0
# Retry counts are capped per visible page; a manual restart resets the budget.
RETRY_DELAYS_S = (2.0, 5.0, 15.0)
# Startup opens only verified channels. Probe at most three times per NVR,
# spaced apart; a rejected login is NEVER retried automatically.
AUTO_PROBE_MAX_ATTEMPTS = 3
AUTO_PROBE_RETRY_DELAYS_S = (2.0, 5.0)
AUTO_CHANNEL_RETRY_DELAYS_S = (2.0, 5.0)
AUTH_FAILURES = frozenset({
    "LOGIN REJECTED", "LOGIN FAILED", "NVR LOGIN FAILED", "UNAUTHORIZED",
})

Worker = VideoWorker | DVRIPVideoWorker


@dataclass(frozen=True)
class Assignment:
    slot: int
    direct: Source | None
    fallback: Source | None


class PresetActionRow(QWidget):
    """Reveal row actions without reallocating their layout space."""

    def __init__(self, *, active=False, parent=None):
        super().__init__(parent)
        self.setObjectName("presetCard")
        self.setProperty("active", active)
        self._hovered = False
        self._actions = ()
        QApplication.instance().focusChanged.connect(self._focus_changed)

    def set_actions(self, *buttons):
        self._actions = buttons
        for button in buttons:
            policy = button.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            button.setSizePolicy(policy)
        self._sync_actions()

    def _sync_actions(self):
        focus = QApplication.focusWidget()
        keyboard_focus = focus is not None and self.isAncestorOf(focus)
        visible = self.isEnabled() and (
            self._hovered or bool(self.property("active")) or keyboard_focus
        )
        for button in self._actions:
            button.setVisible(visible)
        self.update()

    def paintEvent(self, event):
        # Match the inventory delegate: one continuous rounded highlight,
        # with no independent fill behind the name button.
        active = bool(self.property("active"))
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#141C26"))
        if not active and not (self._hovered and self.isEnabled()):
            painter.end()
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(INVENTORY_SELECTED if active else INVENTORY_HOVER))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(3, 2, -3, -2), 6, 6)
        painter.end()

    def _focus_changed(self, previous, current):
        if any(widget is not None and self.isAncestorOf(widget)
               for widget in (previous, current)):
            self._sync_actions()

    def enterEvent(self, event):
        self._hovered = True
        self._sync_actions()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._sync_actions()
        super().leaveEvent(event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and hasattr(self, "_actions"):
            self._sync_actions()


class CamWallWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("CamWall — CCTV Wall")
        self.setWindowIcon(app_icon())
        self.resize(1500, 900)
        self.setStyleSheet(APP_STYLESHEET)
        self.camera_count = 64 if os.environ.get("CAMWALL_DEV_MODE") == "1" else 0
        self.per_page = 16
        self.page = 0
        self._entries: list[CameraEntry] = []
        self._slot_camera: dict[int, int] = {}
        self._group_filter: str | None = None
        self._search_text = ""
        self._focus_return_page: int | None = None
        self._focus_return_demo_count = 0
        self._demo_count = 0
        self._nvr_logins: dict[str, NVRConfig] = {}
        self._saved_nvrs: list[NVRSetup] = []
        self._selected_hosts: set[str] = set()
        self._frame_telemetry = FrameTelemetry()
        self._soak = SoakRecorder()
        self._last_diagnostics_text = ""
        self._resource_processes = {}
        self._resource_summary = "CPU/RAM: not sampled"
        self._resource_sample_at = 0.0
        self._active: dict[int, Worker] = {}
        self._retiring: set[Worker] = set()
        self._pending: list[Assignment] | None = None
        self._starting_hosts: dict[int, str] = {}
        self._connection_due = 0.0
        self._host_last_launch: dict[str, float] = {}
        self._last_launch_host: str | None = None
        self._host_cooldowns: dict[str, float] = {}
        self._auth_blocked_hosts: set[str] = set()
        self._verification_dirty = False
        self._loading_animation_at = 0.0
        self._phases: dict[int, str] = {}
        self._started: dict[int, float] = {}
        self._first_frame_ms: dict[int, int] = {}
        self._queued_at: dict[int, float] = {}
        self._queue_ms: dict[int, int] = {}
        self._timing_out: set[int] = set()
        self._retry_due: dict[int, float] = {}
        self._retry_attempts: dict[int, int] = {}
        self._retry_targets: dict[int, tuple[Source | None, str]] = {}
        self._last_status: dict[int, str] = {}
        self._playing_profiles = False
        self._closing = False
        self._single_slot: int | None = None
        self.tiles: list[CameraTile] = []
        self._tile_pool: list[CameraTile] = []
        self._visible_tiles: dict[int, CameraTile] = {}

        self._selected_device: str | None = None
        self._layouts = load_layouts()
        self._display_names = load_names()
        self._custom_view_id: str | None = None
        self._custom_saved_page = 0
        self._editing_layout = False
        self._inline_editor = None
        self._preset_selection_mode = False
        self._selected_presets = set()
        self._preset_checks = {}
        self._edit_resume = False
        self._all_grid = load_grid_preference()
        # Restore only non-secret UI state, before wiring widget signals.
        self._saved_grid = load_grid_preference()
        self._auto_connect_enabled = load_auto_connect_preference()
        self._trusted_startup_hosts = load_verified_hosts()
        self._verified_channels = load_verified_channels()
        self._session_live_hosts: set[str] = set()
        self._session_live_channels: set[tuple[str, int]] = set()
        self._auto_session = False
        self._auto_probe_queue: list[tuple[str, Assignment]] = []
        self._auto_queued: dict[str, list[Assignment]] = {}
        self._auto_ready: list[tuple[str, Assignment]] = []
        self._auto_wait_host: str | None = None
        self._auto_wait_slot: int | None = None
        self._auto_inflight: dict[int, str] = {}
        self._auto_probe_alternates: dict[str, list[Assignment]] = {}
        self._auto_probe_current: dict[str, Assignment] = {}
        self._auto_probe_attempts: dict[str, int] = {}
        self._auto_probe_due: dict[str, float] = {}
        self._auto_channel_attempts: dict[int, int] = {}
        self._auto_channel_due: dict[int, float] = {}
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        self.toolbar = QWidget()
        self.toolbar.setObjectName("header")
        toolbar = QHBoxLayout(self.toolbar)
        toolbar.setContentsMargins(16, 6, 16, 6)
        toolbar.setSpacing(9)
        main.addWidget(self.toolbar)
        brand_block = QWidget()
        brand_row = QHBoxLayout(brand_block)
        brand_row.setContentsMargins(0, 0, 16, 0)
        brand_row.setSpacing(8)
        brand_mark = QLabel()
        brand_mark.setPixmap(app_icon().pixmap(32, 32))
        brand_row.addWidget(brand_mark)
        brand_layout = QVBoxLayout()
        brand_row.addLayout(brand_layout)
        brand_layout.setContentsMargins(0, 0, 0, 0)
        brand_layout.setSpacing(1)
        brand = QLabel("CamWall")
        brand.setObjectName("brand")
        brand_layout.addWidget(brand)
        caption = QLabel("LOCAL CCTV VIEWER")
        caption.setObjectName("subbrand")
        brand_layout.addWidget(caption)
        brand.setToolTip("Local camera monitor · No recording · NVR settings unchanged")
        toolbar.addWidget(brand_block)

        self.monitor_tab = QPushButton("Monitor")
        self.devices_tab = QPushButton("Recorders")
        set_button_icon(self.monitor_tab, "monitor")
        set_button_icon(self.devices_tab, "server")
        for btn in (self.monitor_tab, self.devices_tab):
            btn.setObjectName("nav")
            btn.setCheckable(True)
            toolbar.addWidget(btn)
        self.monitor_tab.setToolTip("Watch live CCTV from connected recorders.")
        self.devices_tab.setToolTip("Manage recorders, cameras and configuration.")
        self.monitor_tab.clicked.connect(lambda: self._switch_view("monitor"))
        self.devices_tab.clicked.connect(lambda: self._switch_view("devices"))
        toolbar.addStretch()
        self.header_state = QLabel("Local viewer")
        self.header_state.setObjectName("meta")
        self.header_state.hide()
        self.about_button = QPushButton(f"v{__version__}")
        self.about_button.setObjectName("ghost")
        self.about_button.setToolTip("About CamWall")
        set_button_icon(self.about_button, "info", size=16)
        self.about_button.clicked.connect(self.show_about)
        toolbar.addWidget(self.about_button)
        self.fullscreen_button = QPushButton()
        self.fullscreen_button.setObjectName("ghost")
        self.fullscreen_button.setCursor(Qt.CursorShape.ArrowCursor)
        self.fullscreen_button.clicked.connect(self.toggle_fullscreen)
        self._fullscreen_restore_maximized = False
        toolbar.addWidget(self.fullscreen_button)
        self._sync_fullscreen_button()

        self.views = QStackedWidget()
        main.addWidget(self.views, 1)
        self.monitor_view = QWidget()
        self.monitor_view.setObjectName("monitorView")
        self.views.addWidget(self.monitor_view)
        monitor_layout = QVBoxLayout(self.monitor_view)
        monitor_layout.setContentsMargins(0, 0, 0, 0)
        monitor_layout.setSpacing(0)

        monitor_heading = QHBoxLayout()
        heading_col = QVBoxLayout()
        heading_col.setSpacing(1)
        eyebrow = QLabel("MONITOR / LIVE WALL")
        eyebrow.setObjectName("eyebrow")
        heading_col.addWidget(eyebrow)
        self.view_heading = QLabel("All cameras")
        self.view_heading.setObjectName("pageTitle")
        heading_col.addWidget(self.view_heading)
        self.view_subheading = QLabel("Page 1 of 1")
        self.view_subheading.setObjectName("meta")
        heading_col.addWidget(self.view_subheading)
        eyebrow.hide()
        monitor_heading.addLayout(heading_col)
        monitor_heading.addStretch()
        self.info_label = QLabel("Add an NVR in Devices to start watching.")
        self.info_label.setObjectName("meta")
        monitor_heading.addWidget(self.info_label)
        self.monitor_inventory_total = QLabel("0 NVRs · 0 cameras")
        self.monitor_inventory_total.setObjectName("meta")
        self.monitor_inventory_total.setStyleSheet("font-weight: 600; color: #A6C8DA;")
        self.monitor_inventory_total.setToolTip("Total configured inventory, across all pages")


        self.controls = QWidget()
        self.controls.setObjectName("panel")
        playback = QHBoxLayout(self.controls)
        # Give controls room to breathe without restoring the tall header.
        playback.setContentsMargins(12, 7, 12, 7)
        playback.setSpacing(9)

        self.view_combo = ChevronComboBox(self.controls)
        self.view_combo.setMinimumWidth(120)
        self.view_combo.setToolTip("Select All cameras or a saved preset")
        self.view_combo.currentIndexChanged.connect(self._choose_view)
        self.view_combo.hide()


        playback.addWidget(QLabel("GRID"))
        self.layout_combo = ChevronComboBox()
        self.layout_combo.setMinimumWidth(120)
        self.layout_combo.setToolTip("Choose how many cameras appear in the grid")
        for size in SUPPORTED_LAYOUTS:
            side = math.isqrt(size)
            self.layout_combo.addItem(f"{side} × {side}", size)
        self.layout_combo.addItem("Auto · fit cameras", None)
        saved_index = self.layout_combo.findData(self._saved_grid)
        self.layout_combo.setCurrentIndex(
            saved_index if saved_index >= 0 else self.layout_combo.count() - 1
        )
        if self._saved_grid is not None:
            self.per_page = self._saved_grid
        self.layout_combo.setToolTip(
            "Auto fits the number of cameras; choose a fixed grid if preferred"
        )
        self.layout_combo.currentIndexChanged.connect(self.change_layout)
        playback.addWidget(self.layout_combo)

        self.prev_button = QPushButton()
        set_button_icon(self.prev_button, "chevron-left")
        self.prev_button.setFixedWidth(36)
        self.prev_button.setAccessibleName("Previous page")
        self.prev_button.setToolTip("Previous page")
        self.prev_button.clicked.connect(lambda: self.navigate(-1))

        self.page_label = QLabel("01 / 01")
        self.page_label.setObjectName("summary")
        self.page_label.setMinimumWidth(58)
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.next_button = QPushButton()
        set_button_icon(self.next_button, "chevron-right")
        self.next_button.setFixedWidth(36)
        self.next_button.setAccessibleName("Next page")
        self.next_button.setToolTip("Next page")
        self.next_button.clicked.connect(lambda: self.navigate(1))


        self.rotate_title = QLabel("Auto rotate")
        self.rotate_title.setToolTip("Automatically move to the next camera page")
        playback.addWidget(self.rotate_title)
        self.rotate_button = ToggleSwitch()
        self.rotate_button.toggled.connect(self.toggle_rotation)
        playback.addWidget(self.rotate_button)
        self.rotate_status = QLabel("Off")
        self.rotate_status.setObjectName("meta")
        self.rotate_status.setMinimumWidth(26)
        playback.addWidget(self.rotate_status)
        self.rotate_status.hide()
        self.rotate_interval_label = QLabel("Every")
        playback.addWidget(self.rotate_interval_label)
        self.rotate_interval_label.hide()
        self.rotate_interval_combo = ChevronComboBox()
        self.rotate_interval_combo.setFixedWidth(120)
        self.rotate_interval_combo.setEnabled(False)
        self.rotate_interval_label.setEnabled(False)
        self.rotate_interval_combo.setToolTip("Time between automatic page changes")
        for minutes in ROTATION_INTERVALS_MINUTES:
            self.rotate_interval_combo.addItem(f"{minutes} min", minutes)
        self.rotate_interval_combo.setCurrentIndex(
            ROTATION_INTERVALS_MINUTES.index(self._layouts.rotation_minutes)
        )
        self.rotate_interval_combo.currentIndexChanged.connect(
            self.change_rotation_interval_choice
        )
        playback.addWidget(self.rotate_interval_combo)
        self.rotation_settings_button = QPushButton("Playlist")
        self.rotation_settings_button.setCursor(Qt.CursorShape.ArrowCursor)
        set_button_icon(self.rotation_settings_button, "playlist", size=16)
        self.rotation_settings_button.setToolTip("Rotation playlist settings")
        self.rotation_settings_button.clicked.connect(self.open_rotation_settings)
        # Inline, non-interactive countdown: clock glyph + time, no card border.
        self.rotate_countdown_group = QWidget()
        countdown_layout = QHBoxLayout(self.rotate_countdown_group)
        countdown_layout.setContentsMargins(0, 0, 0, 0)
        countdown_layout.setSpacing(5)
        self.rotate_clock = QLabel()
        self.rotate_clock.setPixmap(vector_icon("clock", "#9FE6D5", 16).pixmap(16, 16))
        countdown_layout.addWidget(self.rotate_clock)
        self.rotate_countdown = QLabel("05:00")
        self.rotate_countdown.setObjectName("rotateCountdown")
        self.rotate_countdown.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.rotate_countdown.setMinimumWidth(70)
        countdown_layout.addWidget(self.rotate_countdown)
        self.rotate_countdown_group.setToolTip(
            "Time remaining before the next automatic camera page"
        )
        self.rotate_countdown_group.hide()
        playback.addWidget(self.rotate_countdown_group)
        playback.addWidget(self.rotation_settings_button)

        self.back_button = QPushButton("Back to grid")
        set_button_icon(self.back_button, "arrow-left")
        self.back_button.setObjectName("ghost")
        self.back_button.clicked.connect(self.back_to_grid)
        self.back_button.hide()
        playback.addWidget(self.back_button)
        playback.addStretch()

        self.demo_slots_label = QLabel("Demo slots")
        self.slots_spin = QSpinBox()
        self.slots_spin.setRange(1, 1000)
        self.slots_spin.setValue(self.camera_count)
        self.slots_spin.valueChanged.connect(self.change_count)
        self.demo_buttons = []
        if os.environ.get("CAMWALL_DEV_MODE") == "1":
            playback.addWidget(self.demo_slots_label)
            playback.addWidget(self.slots_spin)
            for n in (1, 4, 16):
                btn = QPushButton(f"Demo {n}")
                btn.clicked.connect(lambda _=False, count=n: self.play_demo(count))
                playback.addWidget(btn)
                self.demo_buttons.append(btn)
        else:
            self.demo_slots_label.hide()
            self.slots_spin.hide()
        self.startup_label = QLabel("Auto connect")
        self.startup_label.setToolTip(
            "Auto-connect only recorders previously verified with live video "
            "and saved in your system credential vault"
        )
        self.startup_toggle = ToggleSwitch()
        self.startup_toggle.setAccessibleName("Start live view on launch")
        self.startup_toggle.setToolTip(
            "Reopen verified recorders automatically after a successful manual view; "
            "never try an unverified login at startup"
        )
        self.startup_toggle.setChecked(self._auto_connect_enabled)
        self.startup_toggle.toggled.connect(self._change_startup_autoconnect)

        self.connect_button = QPushButton("Connect")
        set_button_icon(self.connect_button, "link", color="#081923")
        self.connect_button.setObjectName("primary")
        self.connect_button.clicked.connect(self._manual_connect)

        self.stop_button = QPushButton("Stop")
        set_button_icon(self.stop_button, "stop")
        self.stop_button.clicked.connect(lambda: self.stop_streams())


        body = QHBoxLayout()
        body.setSpacing(0)
        monitor_layout.addLayout(body, 1)
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setMinimumWidth(230)
        self.sidebar.setMaximumWidth(520)
        sidebar_details = load_sidebar_details()
        self._expanded_sidebar_width = sidebar_details.get("width", 250)
        self.monitor_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.monitor_splitter.setObjectName("monitorSplitter")
        self.monitor_splitter.setChildrenCollapsible(False)
        self.monitor_splitter.setHandleWidth(8)
        self.monitor_splitter.setOpaqueResize(True)
        self.monitor_splitter.addWidget(self.sidebar)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(12, 12, 12, 12)
        side.setSpacing(9)
        self.views_section = QWidget()
        views_layout = QVBoxLayout(self.views_section)
        views_layout.setContentsMargins(0,0,0,0)
        views_layout.setSpacing(9)
        sidebar_header = QHBoxLayout()
        sidebar_header.setSpacing(4)
        self.views_section_button = self._section_button("VIEWS")
        sidebar_header.addWidget(self.views_section_button,1)
        self.collapse_sources_button = QPushButton()
        self.collapse_sources_button.setObjectName("ghost")
        self.collapse_sources_button.setFixedSize(34, 34)
        set_button_icon(self.collapse_sources_button, "panel-collapse")
        self.collapse_sources_button.setAccessibleName("Collapse camera sources")
        self.collapse_sources_button.setToolTip("Collapse camera sources")
        self.collapse_sources_button.clicked.connect(
            lambda: self.set_sources_collapsed(True)
        )
        sidebar_header.addWidget(self.collapse_sources_button)
        views_layout.addLayout(sidebar_header)
        self.views_section_body = QWidget()
        view_body = QVBoxLayout(self.views_section_body)
        view_body.setContentsMargins(0,0,0,0)
        view_body.setSpacing(9)
        views_layout.addWidget(self.views_section_body,1)
        self.all_button = QPushButton("All cameras")
        set_button_icon(self.all_button, "grid")
        self.all_button.setObjectName("presetRow")
        self.all_button.setCheckable(True)
        self.all_button.clicked.connect(lambda: self._select_sidebar_view(None))
        view_body.addWidget(self.all_button)
        preset_header = QHBoxLayout()
        preset_title = QLabel("PRESETS")
        preset_title.setObjectName("eyebrow")
        preset_header.addWidget(preset_title)
        preset_header.addStretch()
        self.preset_search_button = QPushButton()
        self.preset_search_button.setObjectName("sidebarAction")
        self.preset_search_button.setFixedSize(25,25)
        self.preset_search_button.setCursor(Qt.CursorShape.ArrowCursor)
        self.preset_search_button.setCheckable(True)
        set_button_icon(self.preset_search_button, "search", size=14)
        self.preset_search_button.setAccessibleName("Search presets")
        self.preset_search_button.setToolTip("Search presets")
        self.preset_search_button.toggled.connect(self._toggle_preset_search)
        preset_header.addWidget(self.preset_search_button)
        self.preset_select_button = QPushButton("Select")
        self.preset_select_button.setObjectName("sidebarAction")
        self.preset_select_button.setFixedHeight(25)
        self.preset_select_button.setCursor(Qt.CursorShape.ArrowCursor)
        self.preset_select_button.setToolTip("Select multiple presets to delete")
        self.preset_select_button.clicked.connect(self._toggle_preset_selection)
        preset_header.addWidget(self.preset_select_button)
        self.sidebar_new_preset = QPushButton("New")
        self.sidebar_new_preset.setObjectName("sidebarAction")
        self.sidebar_new_preset.setFixedHeight(25)
        self.sidebar_new_preset.setCursor(Qt.CursorShape.ArrowCursor)
        set_button_icon(self.sidebar_new_preset, "plus", size=14)
        self.sidebar_new_preset.setAccessibleName("New preset")
        self.sidebar_new_preset.setToolTip("Create a new preset")
        self.sidebar_new_preset.clicked.connect(lambda: self.open_layout_editor(blank=True))
        preset_header.addWidget(self.sidebar_new_preset)
        view_body.addLayout(preset_header)
        self.preset_search_box = QLineEdit()
        self.preset_search_box.setPlaceholderText("Search presets…")
        self.preset_search_box.setClearButtonEnabled(True)
        self.preset_search_box.setAccessibleName("Search presets")
        self.preset_search_box.hide()
        self.preset_search_box.installEventFilter(self)
        self.preset_search_box.textChanged.connect(self._filter_preset_rows)
        view_body.addWidget(self.preset_search_box)
        self.preset_bulk_bar = QWidget()
        bulk = QHBoxLayout(self.preset_bulk_bar)
        bulk.setContentsMargins(0,0,0,0)
        bulk.setSpacing(5)
        self.preset_select_all = SelectionCheckBox("All")
        self.preset_select_all.setAccessibleName("Select all presets")
        self.preset_select_all.clicked.connect(self._select_all_presets)
        bulk.addWidget(self.preset_select_all)
        bulk.addStretch()
        self.preset_bulk_delete = QPushButton("Delete (0)")
        self.preset_bulk_delete.setObjectName("presetBulkDelete")
        self.preset_bulk_delete.setFixedHeight(25)
        self.preset_bulk_delete.setCursor(Qt.CursorShape.ArrowCursor)
        set_button_icon(self.preset_bulk_delete,"trash",color="#F3B7BC",size=14)
        self.preset_bulk_delete.clicked.connect(lambda: self._delete_presets(set(self._selected_presets)))
        bulk.addWidget(self.preset_bulk_delete)
        self.preset_bulk_bar.hide()
        view_body.addWidget(self.preset_bulk_bar)
        self.preset_scroll = QScrollArea()
        self.preset_scroll.setWidgetResizable(True)
        self.preset_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.preset_scroll.setMinimumHeight(36)
        self.preset_scroll.setObjectName("presetScroll")
        self.preset_list = QWidget()
        self.preset_rows = QVBoxLayout(self.preset_list)
        self.preset_rows.setContentsMargins(0, 0, 0, 0)
        self.preset_rows.setSpacing(4)
        self.preset_scroll.setWidget(self.preset_list)
        # The handle lets the operator redistribute sidebar height without
        # recreating the tree, preset buttons or live video tiles.
        self.sidebar_splitter = QSplitter(Qt.Orientation.Vertical)
        self.sidebar_splitter.setObjectName("sidebarSplitter")
        self.sidebar_splitter.setChildrenCollapsible(False)
        self.sidebar_splitter.setHandleWidth(8)
        self.sidebar_splitter.setOpaqueResize(True)
        view_body.addWidget(self.preset_scroll,1)
        self.sidebar_splitter.addWidget(self.views_section)
        self.camera_section = QWidget()
        camera_outer = QVBoxLayout(self.camera_section)
        camera_outer.setContentsMargins(0,0,0,0)
        camera_outer.setSpacing(9)
        self.cameras_section_button = self._section_button("CAMERAS")
        camera_outer.addWidget(self.cameras_section_button)
        self.cameras_section_body = QWidget()
        camera_outer.addWidget(self.cameras_section_body,1)
        camera_layout = QVBoxLayout(self.cameras_section_body)
        camera_layout.setContentsMargins(0, 0, 0, 0)
        camera_layout.setSpacing(9)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search camera or NVR…")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.textChanged.connect(self.search_cameras)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(100)
        self.search_timer.timeout.connect(self._apply_sidebar_search)
        camera_layout.addWidget(self.search_box)
        self.search_empty_label = QLabel("No cameras found")
        self.search_empty_label.setObjectName("meta")
        self.search_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.search_empty_label.setWordWrap(True)
        self.search_empty_label.hide()
        camera_layout.addWidget(self.search_empty_label)
        self.tree = CameraTree()
        self.tree.restore_collapsed_groups(sidebar_details.get("collapsed_hosts", []))
        self.tree.itemClicked.connect(self.select_tree_item)
        self.tree.camera_name_submitted.connect(self.save_inline_camera_name)
        self.tree.recorder_drag_started.connect(self._recorder_drag_preview)
        self.tree.inventory_drag_finished.connect(self._end_inventory_drag)
        self.tree.setHeaderHidden(True)
        group_heading = QHBoxLayout()
        group_heading.setSpacing(4)
        group_label = QLabel("CAMERAS BY RECORDER")
        group_label.setObjectName("meta")
        group_heading.addWidget(group_label)
        group_heading.addStretch()
        self.toggle_recorder_groups_button = QPushButton("Collapse all")
        self.toggle_recorder_groups_button.setObjectName("ghost")
        self.toggle_recorder_groups_button.setFixedHeight(25)
        self.toggle_recorder_groups_button.setStyleSheet(
            "QPushButton { font-size: 10px; padding: 2px 4px; min-height: 0px; }"
        )
        self.toggle_recorder_groups_button.setCursor(Qt.CursorShape.ArrowCursor)
        self.toggle_recorder_groups_button.clicked.connect(self.tree.toggle_all_recorder_groups)
        self.tree.group_expansion_changed.connect(self._sync_recorder_group_button)
        group_heading.addWidget(self.toggle_recorder_groups_button)
        camera_layout.addLayout(group_heading)
        camera_layout.addWidget(self.tree, 1)
        self.sidebar_splitter.addWidget(self.camera_section)
        self.sidebar_splitter.setStretchFactor(0, 1)
        self.sidebar_splitter.setStretchFactor(1, 1)
        self._views_collapsed, self._cameras_collapsed, self._views_percent = load_sidebar_preference()
        self._section_layout_updating = False
        self.views_section_button.clicked.connect(lambda: self.set_sidebar_section_collapsed("views", not self._views_collapsed))
        self.cameras_section_button.clicked.connect(lambda: self.set_sidebar_section_collapsed("cameras", not self._cameras_collapsed))
        self.sidebar_splitter.splitterMoved.connect(self._remember_sidebar_ratio)
        handle = self.sidebar_splitter.handle(1)
        handle.setToolTip("Drag up or down to resize Presets and Cameras")
        handle.setAccessibleName("Resize Presets and Cameras")
        handle.setCursor(Qt.CursorShape.SplitVCursor)
        side.addWidget(self.sidebar_splitter, 1)
        self.sidebar_section_spacer = QWidget()
        side.addWidget(self.sidebar_section_spacer, 1)
        self._apply_sidebar_sections()
        self._sync_recorder_group_button()
        footer_divider = QFrame()
        footer_divider.setFixedHeight(1)
        footer_divider.setStyleSheet("background: #33485A; border: none;")
        side.addWidget(footer_divider)
        self.inventory_footer = QWidget(self.sidebar)
        self.inventory_footer.setFixedHeight(28)
        footer = QHBoxLayout(self.inventory_footer)
        footer.setContentsMargins(2, 0, 2, 0)
        footer.setSpacing(5)
        server_icon = QLabel()
        server_icon.setPixmap(vector_icon("server", "#8BAABD", 16).pixmap(16,16))
        footer.addWidget(server_icon)
        self.monitor_nvr_count = QLabel("0 NVRs")
        self.monitor_nvr_count.setObjectName("meta")
        footer.addWidget(self.monitor_nvr_count)
        footer.addStretch()
        camera_icon = QLabel()
        camera_icon.setPixmap(vector_icon("camera", "#8BAABD", 16).pixmap(16,16))
        footer.addWidget(camera_icon)
        self.monitor_camera_count = QLabel("0 cameras")
        self.monitor_camera_count.setObjectName("meta")
        footer.addWidget(self.monitor_camera_count)
        self.monitor_inventory_total.setParent(self.inventory_footer)
        self.monitor_inventory_total.hide()
        self.inventory_footer.setToolTip("Total configured NVRs and cameras")
        side.addWidget(self.inventory_footer)

        self.sidebar_rail = QWidget()
        self.sidebar_rail.setObjectName("sidebar")
        self.sidebar_rail.setFixedWidth(46)
        collapsed_layout = QVBoxLayout(self.sidebar_rail)
        collapsed_layout.setContentsMargins(5, 8, 5, 8)
        self.expand_sources_button = QPushButton()
        self.expand_sources_button.setObjectName("ghost")
        self.expand_sources_button.setFixedSize(34, 34)
        set_button_icon(self.expand_sources_button, "panel-expand")
        self.expand_sources_button.setAccessibleName("Expand camera sources")
        self.expand_sources_button.setToolTip("Expand camera sources")
        self.expand_sources_button.clicked.connect(
            lambda: self.set_sources_collapsed(False)
        )
        collapsed_layout.addWidget(self.expand_sources_button)
        collapsed_layout.addStretch()
        body.addWidget(self.sidebar_rail)
        self.sidebar_rail.hide()

        self.wall_panel = QWidget()
        self.wall_panel.setObjectName("wallContent")
        wall_outer = QVBoxLayout(self.wall_panel)
        wall_outer.setContentsMargins(16, 12, 16, 9)
        wall_outer.setSpacing(8)
        monitor_heading.addWidget(self.startup_label)
        monitor_heading.addWidget(self.startup_toggle)
        self.startup_toggle.setToolTip("Start verified live view on launch")
        monitor_heading.addWidget(self.connect_button)
        monitor_heading.addWidget(self.stop_button)
        self.monitor_heading = monitor_heading
        self.wall_outer = wall_outer
        wall_outer.addLayout(monitor_heading)
        wall_outer.addWidget(self.controls)
        wall_header = QHBoxLayout()
        self.wall_title = QLabel("Camera wall")
        self.wall_title.setObjectName("sectionTitle")
        self.wall_title.hide()
        self.wall_arrange_hint = QLabel("Drag cameras to swap · Saved automatically")
        self.wall_arrange_hint.setObjectName("meta")
        self.wall_arrange_hint.setToolTip(
            "Drag a camera tile onto another tile to exchange positions. "
            "A saved My Wall view is created automatically on the first swap."
        )
        self.wall_arrange_hint.hide()
        wall_header.addStretch()
        self.wall_stats = QLabel("0/0 live")
        self.wall_stats.setObjectName("meta")
        wall_header.addWidget(self.wall_stats)

        self.wall = RecorderDropWall()
        self.wall.recorder_dropped.connect(self.fill_wall_from_recorder)
        self.grid = QGridLayout(self.wall)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(7)
        self.content_stack = QStackedWidget()
        self.live_content = QWidget()
        live_layout = QVBoxLayout(self.live_content)
        live_layout.setContentsMargins(0,0,0,0)
        live_layout.setSpacing(8)
        live_layout.addWidget(self.wall, 1)
        # Equal-width side columns keep navigation anchored at the exact
        # center of the wall, independent of status text and countdown.
        self.wall_footer = QWidget()
        footer_row = QGridLayout(self.wall_footer)
        footer_row.setContentsMargins(0, 0, 0, 0)
        footer_row.setHorizontalSpacing(8)
        footer_row.setColumnStretch(0, 1)
        footer_row.setColumnStretch(2, 1)
        self.wall_stats.setMinimumWidth(0)
        self.wall_stats.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        footer_row.addWidget(self.wall_stats, 0, 0)
        self.page_navigation = QWidget()
        navigation = QHBoxLayout(self.page_navigation)
        navigation.setContentsMargins(0, 0, 0, 0)
        navigation.setSpacing(8)
        self.page_label.setFixedWidth(76)
        navigation.addWidget(self.prev_button)
        navigation.addWidget(self.page_label)
        navigation.addWidget(self.next_button)
        self.page_navigation.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        footer_row.addWidget(self.page_navigation, 0, 1, Qt.AlignmentFlag.AlignCenter)
        footer_row.addWidget(QWidget(), 0, 2)
        live_layout.addWidget(self.wall_footer)
        self.content_stack.addWidget(self.live_content)
        wall_outer.addWidget(self.content_stack,1)
        self.monitor_splitter.addWidget(self.wall_panel)
        self.monitor_splitter.setStretchFactor(0, 0)
        self.monitor_splitter.setStretchFactor(1, 1)
        self.monitor_splitter.setSizes([self._expanded_sidebar_width, 1500-self._expanded_sidebar_width])
        divider = self.monitor_splitter.handle(1)
        divider.setCursor(Qt.CursorShape.SplitHCursor)
        divider.setToolTip("Drag left or right to resize the sidebar")
        divider.setAccessibleName("Resize sidebar width")
        body.addWidget(self.monitor_splitter, 1)

        self.devices_view = QWidget()
        self.views.addWidget(self.devices_view)
        devices_layout = QVBoxLayout(self.devices_view)
        devices_layout.setContentsMargins(16, 12, 16, 10)
        devices_layout.setSpacing(12)
        devices_heading = QHBoxLayout()
        devices_copy = QVBoxLayout()
        devices_copy.setSpacing(3)
        overline = QLabel("SOURCES / DEVICE MANAGER")
        overline.setObjectName("eyebrow")
        devices_copy.addWidget(overline)
        dev_title = QLabel("Your recorders")
        dev_title.setObjectName("pageTitle")
        devices_copy.addWidget(dev_title)
        dev_subtitle = QLabel(
            "Manage connections and channel ranges. Saving never contacts an NVR."
        )
        dev_subtitle.setObjectName("meta")
        devices_copy.addWidget(dev_subtitle)
        devices_heading.addLayout(devices_copy)
        devices_heading.addStretch()
        self.recorder_inventory_total = QLabel("0 NVRs · 0 cameras")
        self.recorder_inventory_total.setObjectName("meta")
        self.recorder_inventory_total.setStyleSheet("font-weight: 600; color: #A6C8DA;")
        self.recorder_inventory_total.setToolTip("Total configured inventory, including hidden search results")
        devices_heading.addWidget(self.recorder_inventory_total)
        self.import_button = QPushButton("Import")
        set_button_icon(self.import_button, "download")
        self.import_button.clicked.connect(self.import_inventory)
        devices_heading.addWidget(self.import_button)
        self.export_button = QPushButton("Export")
        set_button_icon(self.export_button, "upload")
        self.export_button.clicked.connect(self.open_export_dialog)
        devices_heading.addWidget(self.export_button)
        self.add_device_button = QPushButton("Add NVR")
        set_button_icon(self.add_device_button, "plus", color="#081923")
        self.add_device_button.setObjectName("primary")
        self.add_device_button.clicked.connect(self.add_nvr)
        devices_heading.addWidget(self.add_device_button)
        devices_layout.addLayout(devices_heading)

        actions = QHBoxLayout()
        self.device_select_all = SelectionCheckBox("Select all")
        self.device_select_all.toggled.connect(self._select_all_devices)
        actions.addWidget(self.device_select_all)
        self.selected_count_label = QLabel("0 selected")
        self.selected_count_label.setObjectName("meta")
        actions.addWidget(self.selected_count_label)
        self.delete_selected_button = QPushButton("Delete selected")
        set_button_icon(self.delete_selected_button, "trash", color="#FFF7F7")
        self.delete_selected_button.setObjectName("danger")
        self.delete_selected_button.setEnabled(False)
        self.delete_selected_button.clicked.connect(self._delete_selected)
        actions.addWidget(self.delete_selected_button)
        actions.addStretch()
        self.device_search = QLineEdit()
        self.device_search.setPlaceholderText("Search recorders…")
        self.device_search.setMaximumWidth(280)
        self.device_search.setClearButtonEnabled(True)
        self.device_search.textChanged.connect(self._refresh_devices)
        actions.addWidget(self.device_search)
        devices_layout.addLayout(actions)

        self.devices_scroll = QScrollArea()
        self.devices_scroll.setWidgetResizable(True)
        self.devices_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.devices_scroll.viewport().setStyleSheet("background: #0A1018;")
        self.devices_inner = QWidget()
        self.devices_inner.setObjectName("devicesInner")
        # Scroll-area descendants may not inherit the top-level QSS palette
        # on some GTK Qt builds; row actions use an explicit local style.

        self.devices_list = QVBoxLayout(self.devices_inner)
        self.devices_list.setContentsMargins(4, 4, 4, 4)
        self.devices_list.setSpacing(12)
        self.devices_scroll.setWidget(self.devices_inner)
        devices_layout.addWidget(self.devices_scroll, 1)

        self.footer = QLabel(
            "LOCAL ONLY   /   NO RECORDING   /   NVR SETTINGS UNCHANGED"
        )
        self.footer.setObjectName("meta")
        self.footer.setStyleSheet(
            "padding: 9px 16px; border-top: 1px solid #293948;"
            "background: #0A1018;"
        )
        main.addWidget(self.footer)
        self.footer.hide()
        self._switch_view("monitor")
        self.timer = QTimer(self)
        self.timer.setInterval(self._layouts.rotation_minutes * 60 * 1000)
        self.timer.timeout.connect(self.next_rotated_page)
        self.countdown_timer = QTimer(self)
        self.countdown_timer.setInterval(1000)
        self.countdown_timer.timeout.connect(self._update_rotation_countdown)
        # Safe, staged startup: launch just one recorder probe at a time,
        # then rate-limit channel starts after a real decoded video frame.
        self._auto_launch_timer = QTimer(self)
        self._auto_launch_timer.setInterval(AUTO_LAUNCH_INTERVAL_MS)
        self._auto_launch_timer.timeout.connect(self._advance_auto_start)
        # Manual Connect is staged too: never open 16 sessions simultaneously.
        self._connect_timer = QTimer(self)
        self._connect_timer.setInterval(50)
        self._connect_timer.timeout.connect(self._start_pending)
        self.frame_timer = QTimer(self)
        self.frame_timer.setInterval(33)
        self.frame_timer.timeout.connect(self._drain_frames)
        self.frame_timer.start()
        self.health_timer = QTimer(self)
        self.health_timer.setInterval(1000)
        self.health_timer.timeout.connect(self._check_stalls)
        self.health_timer.timeout.connect(self._update_frame_diagnostics)
        self.health_timer.start()
        self.render_page()
        self._restore_saved_nvrs()
        self._refresh_view_options()
        # Explicit startup preset wins; otherwise restore the last closed view.
        session = load_last_session()
        startup_wall = self._layouts.get(self._layouts.startup_id)
        if startup_wall is not None:
            self._set_custom_view(startup_wall.id, resume=False)
        elif session is not None:
            last_view = self._layouts.get(session["view_id"])
            if last_view is not None:
                self._set_custom_view(last_view.id, resume=False)
            if session["view_id"] is None or last_view is not None:
                self.page = min(session["page"], max(0, self._total_pages() - 1))
                self.render_page()
        else:
            legacy_wall = self._layouts.get(self._layouts.default_id)
            if legacy_wall is not None and legacy_wall.name == "My Wall":
                self._set_custom_view(legacy_wall.id, resume=False)
        if session is not None:
            self.rotate_button.setChecked(session["rotate"])
        # Even when local profiles exist, opening CamWall must never contact
        # the NVR or switch to the device manager automatically.
        self._switch_view("monitor")
        if self._saved_nvrs:
            needs_login = sum(
                1 for profile in self._saved_nvrs
                if not (
                    (login := self._nvr_logins.get(profile.host))
                    and login.username and login.password
                )
            )
            if needs_login:
                self.info_label.setText(
                    f"{needs_login} recorder(s) need login · "
                    "Go to Recorders → Edit"
                )
            else:
                self.info_label.clear()
        if sidebar_details.get("preset_search_open", False):
            self.preset_search_button.blockSignals(True)
            self.preset_search_button.setChecked(True)
            self.preset_search_button.blockSignals(False)
            self.preset_search_box.show()
        if sidebar_details.get("rail_collapsed", False):
            width = self._expanded_sidebar_width
            self.set_sources_collapsed(True)
            self._expanded_sidebar_width = width
        # Defer until the widget is fully constructed. A disabled preference
        # or missing vault credentials never performs network I/O.
        QTimer.singleShot(0, self._start_verified_cameras_on_launch)

    def _sync_recorder_group_button(self) -> None:
        groups = self.tree.visible_recorder_groups()
        collapse = any(item.isExpanded() for item in groups)
        button = self.toggle_recorder_groups_button
        button.setEnabled(bool(groups))
        text = "Collapse all" if collapse else "Expand all"
        button.setText(text)
        button.setAccessibleName(text + " recorder groups")
        button.setToolTip(text + (" matching recorders" if self.tree._searching else " recorders"))
        set_button_icon(button, "chevrons-collapse" if collapse else "chevrons-expand", size=14)

    @staticmethod
    def _section_button(title):
        button = QPushButton(title)
        button.setObjectName("sidebarSection")
        button.setFixedHeight(34)
        button.setCursor(Qt.CursorShape.ArrowCursor)
        return button

    def _remember_sidebar_ratio(self, *_args):
        if self._section_layout_updating or self._views_collapsed or self._cameras_collapsed:
            return
        sizes = self.sidebar_splitter.sizes()
        if len(sizes) == 2 and sum(sizes) > 0:
            self._views_percent = max(10, min(90, round(100 * sizes[0] / sum(sizes))))

    def set_sidebar_section_collapsed(self, section, collapsed):
        if section not in ("views", "cameras"):
            raise ValueError("Unknown sidebar section")
        attr = "_" + section + "_collapsed"
        if getattr(self, attr) == collapsed:
            return
        self._remember_sidebar_ratio()
        setattr(self, attr, collapsed)
        self._apply_sidebar_sections()

    def _apply_sidebar_sections(self):
        self._section_layout_updating = True
        try:
            for section, body, button, collapsed, title in (
                (self.views_section, self.views_section_body, self.views_section_button, self._views_collapsed, "Views"),
                (self.camera_section, self.cameras_section_body, self.cameras_section_button, self._cameras_collapsed, "Cameras"),
            ):
                body.setVisible(not collapsed)
                section.setMinimumHeight(34 if collapsed else 150)
                section.setMaximumHeight(34 if collapsed else 16777215)
                set_button_icon(button, "chevron-right" if collapsed else "chevron-down", color="#75BED4", size=14)
                action = ("Expand " if collapsed else "Collapse ") + title
                button.setAccessibleName(action)
                button.setToolTip(action)
            both = self._views_collapsed and self._cameras_collapsed
            self.sidebar_section_spacer.setVisible(both)
            self.sidebar_splitter.setMaximumHeight(68+self.sidebar_splitter.handleWidth() if both else 16777215)
            self.sidebar_splitter.handle(1).setEnabled(not self._views_collapsed and not self._cameras_collapsed)
            self.sidebar_splitter.setSizes([
                34 if self._views_collapsed else self._views_percent*10,
                34 if self._cameras_collapsed else (100-self._views_percent)*10,
            ])
        finally:
            self._section_layout_updating = False

    def set_sources_collapsed(self, collapsed: bool) -> None:
        """Fold the browser to a narrow rail without altering camera sessions."""
        was_collapsed = self.sidebar.isHidden()
        if collapsed and not was_collapsed:
            self._expanded_sidebar_width = self.sidebar.width()
        self.sidebar.setVisible(not collapsed)
        self.sidebar_rail.setVisible(collapsed)
        if not collapsed and was_collapsed:
            width = self._expanded_sidebar_width
            self.monitor_splitter.setSizes(
                [width, max(1, self.monitor_splitter.width() - width - self.monitor_splitter.handleWidth())]
            )
        self.collapse_sources_button.setEnabled(not collapsed)
        self.expand_sources_button.setEnabled(collapsed)

    def show_about(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("About CamWall")
        dialog.setWindowIcon(app_icon())
        dialog.setFixedWidth(420)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 24, 24, 20)
        layout.setSpacing(10)
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)
        mark = QLabel()
        mark.setPixmap(app_icon().pixmap(72, 72))
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(mark)
        title = QLabel("CamWall")
        title.setObjectName("pageTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        tagline = QLabel("Lightweight Multi-NVR CCTV Viewer")
        tagline.setStyleSheet("color: #82D4EC; font-weight: 600;")
        tagline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(tagline)
        version = QLabel(f"Version {__version__}")
        version.setObjectName("meta")
        version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(version)
        details = QLabel(
            "Live monitoring · Presets · Automatic rotation\n\n"
            "Dahua RTSP / experimental DVRIP\n"
            "Windows / Linux · Python / Qt / FFmpeg\n\n"
            "Read-only viewing. No recording or device configuration changes. "
            "Pre-release hardware compatibility is not yet certified."
        )
        details.setWordWrap(True)
        details.setAlignment(Qt.AlignmentFlag.AlignCenter)
        details.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.MinimumExpanding)
        layout.addWidget(details)
        # Word-wrapped QLabel minimumSizeHint can underestimate its height.
        content_width = dialog.width() - layout.contentsMargins().left() - layout.contentsMargins().right()
        details.ensurePolished()
        details.setMinimumHeight(details.heightForWidth(content_width) + 8)
        support = QPushButton("Support development")
        support.setToolTip("Optional sponsorship via GitHub Sponsors (opens your browser)")
        support.setObjectName("supportDevelopment")
        support.clicked.connect(lambda: self._open_sponsors(dialog))
        layout.addWidget(support)
        close = QPushButton("Close")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        layout.activate()
        dialog.adjustSize()
        dialog.exec()

    def _open_sponsors(self, parent: QWidget) -> None:
        """Open sponsorship only after an explicit click; never send app data."""
        if not QDesktopServices.openUrl(QUrl(SPONSORS_URL)):
            QMessageBox.warning(parent, "Support development",
                                "Could not open your browser. Visit " + SPONSORS_URL)

    def _switch_view(self, view: str) -> None:
        """Switch primary modes without dropping active camera sessions."""
        if self._inline_editor is not None and view != "monitor":
            self.monitor_tab.setChecked(True)
            self.devices_tab.setChecked(False)
            return
        monitor = view == "monitor"
        self.views.setCurrentWidget(self.monitor_view if monitor else self.devices_view)
        self.monitor_tab.setChecked(monitor)
        self.devices_tab.setChecked(not monitor)
        if not monitor:
            self._refresh_devices()

    def _show_recorder_in_monitor(self, host: str) -> None:
        self._clear_sidebar_search()
        self._jump_to_source(host)
        self._switch_view("monitor")

    def _device_action(self, host: str, action: str) -> None:
        """Explicit per-recorder actions, without an overflow menu."""
        if action == "edit":
            self.edit_nvr(host)
        elif action == "remove":
            self._remove_hosts({host})
        elif action == "view":
            self._show_recorder_in_monitor(host)
        self._refresh_devices()

    def _select_all_devices(self, selected: bool) -> None:
        if selected:
            query = self.device_search.text().casefold().strip()
            self._selected_hosts = {
                n.host for n in self._saved_nvrs
                if not query or query in n.host.casefold()
                or query in n.protocol.casefold()
            }
        else:
            self._selected_hosts.clear()
        self._refresh_devices()

    def _toggle_device_selection(self, host: str, selected: bool) -> None:
        if selected:
            self._selected_hosts.add(host)
        else:
            self._selected_hosts.discard(host)
        self._update_bulk_bar()

    def _update_bulk_bar(self) -> None:
        selected = len(self._selected_hosts)
        self.selected_count_label.setText(f"{selected} selected")
        self.delete_selected_button.setEnabled(selected > 0)
        self.delete_selected_button.setVisible(selected > 0)
        filtered = [
            n.host for n in self._saved_nvrs
            if not self.device_search.text().strip()
            or self.device_search.text().casefold() in n.host.casefold()
            or self.device_search.text().casefold() in n.protocol.casefold()
        ]
        self.device_select_all.blockSignals(True)
        self.device_select_all.setChecked(
            bool(filtered) and all(h in self._selected_hosts for h in filtered)
        )
        self.device_select_all.setEnabled(bool(filtered))
        self.device_select_all.blockSignals(False)

    def _delete_selected(self) -> None:
        self._remove_hosts(set(self._selected_hosts))

    def _refresh_inventory_totals(self) -> None:
        # Inventory counts never depend on filtered results, live status or grid size.
        nvr_count = len({entry.nvr_group for entry in self._entries if entry.nvr_group})
        camera_count = len(self._entries)
        text = f"{nvr_count} NVR{'s' if nvr_count != 1 else ''} · {camera_count} camera{'s' if camera_count != 1 else ''}"
        for label in (self.monitor_inventory_total, self.recorder_inventory_total):
            label.setText(text)
        self.monitor_nvr_count.setText(f"{nvr_count} NVR{'s' if nvr_count != 1 else ''}")
        self.monitor_camera_count.setText(f"{camera_count} camera{'s' if camera_count != 1 else ''}")


    def _refresh_devices(self, *_args) -> None:
        if not hasattr(self, "devices_list"):
            return
        self._refresh_inventory_totals()
        self._selected_hosts.intersection_update(n.host for n in self._saved_nvrs)
        while self.devices_list.count():
            item = self.devices_list.takeAt(0)
            if widget := item.widget():
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        query = self.device_search.text().casefold().strip()
        visible = [
            n for n in self._saved_nvrs
            if not query or query in n.host.casefold()
            or query in n.protocol.casefold()
        ]
        if not self._saved_nvrs:
            empty = QWidget()
            empty.setObjectName("emptyState")
            box = QVBoxLayout(empty)
            box.setContentsMargins(32, 48, 32, 48)
            box.setSpacing(13)
            title = QLabel("Add your first recorder")
            title.setObjectName("pageTitle")
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.addWidget(title)
            help_text = QLabel(
                "Add the NVR address, protocol and channels to start.\n"
                "Passwords are stored only with your permission."
            )
            help_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
            help_text.setObjectName("summary")
            box.addWidget(help_text)
            button = QPushButton("Add your first NVR")
            set_button_icon(button, "plus", color="#081923")
            button.setObjectName("primary")
            button.setStyleSheet(
                "QPushButton { background-color: #3B91AE; color: #07141A; "
                "border: 1px solid #59BAD8; border-radius: 8px; "
                "font-weight: 700; padding: 8px 16px; min-height: 26px; }"
                "QPushButton:hover { background-color: #64BDD8; }"
            )
            button.clicked.connect(self.add_nvr)
            box.addWidget(button, alignment=Qt.AlignmentFlag.AlignHCenter)
            self.devices_list.addWidget(empty)
        elif not visible:
            label = QLabel("No recorders match your search")
            label.setObjectName("summary")
            self.devices_list.addWidget(label)
        else:
            header = QFrame()
            header.setObjectName("recorderHeader")
            row = QHBoxLayout(header)
            row.setContentsMargins(14, 5, 14, 5)
            row.addSpacing(35)
            for label, stretch in (("RECORDER", 4), ("PROTOCOL", 2),
                                   ("CHANNELS", 2), ("CREDENTIALS", 3)):
                field = QLabel(label)
                field.setObjectName("eyebrow")
                row.addWidget(field, stretch)
            row.addSpacing(255)
            self.devices_list.addWidget(header)
            for setup in visible:
                card = QFrame()
                card.setObjectName("recorderRow")
                row = QHBoxLayout(card)
                row.setContentsMargins(14, 10, 14, 10)
                row.setSpacing(9)
                check = SelectionCheckBox()
                check.setAccessibleName(f"Select {setup.host}")
                check.setChecked(setup.host in self._selected_hosts)
                check.toggled.connect(
                    lambda checked, host=setup.host:
                    self._toggle_device_selection(host, checked)
                )
                row.addWidget(check)
                name = QLabel(setup.host)
                name.setObjectName("sectionTitle")
                name.setTextFormat(Qt.TextFormat.PlainText)
                name.setToolTip(setup.host)
                row.addWidget(name, 4)
                protocol = QLabel(
                    "Dahua RTSP" if setup.protocol == "dahua"
                    else "DVRIP · experimental"
                )
                protocol.setObjectName("meta")
                row.addWidget(protocol, 2)
                first = setup.first_channel
                channels = QLabel(f"CH {first}–{first + setup.channel_count - 1}")
                channels.setObjectName("meta")
                row.addWidget(channels, 2)
                config = self._nvr_logins.get(setup.host)
                ready = bool(config and config.username)
                credential_status = QLabel(
                    "Ready · saved in vault" if ready and setup.remember_password
                    else "Ready · session only" if ready
                    else "Login required"
                )
                credential_status.setStyleSheet(
                    "color: #6DCCA4;" if ready else "color: #E7B96D;"
                )
                row.addWidget(credential_status, 3)
                edit = QPushButton("Edit")
                edit.setObjectName("rowEdit")
                edit.setStyleSheet(RECORDER_ACTION_STYLES["edit"])
                set_button_icon(edit, "edit", color="#FFFFFF")
                edit.setMinimumWidth(76)
                edit.clicked.connect(
                    lambda _checked=False, host=setup.host:
                    self._device_action(host, "edit")
                )
                row.addWidget(edit)
                view_button = QPushButton("Monitor")
                view_button.setObjectName("rowMonitor")
                view_button.setStyleSheet(RECORDER_ACTION_STYLES["monitor"])
                set_button_icon(view_button, "monitor", color="#FFFFFF")
                view_button.setToolTip("Show this recorder's cameras in Monitor")
                view_button.clicked.connect(
                    lambda _checked=False, host=setup.host:
                    self._device_action(host, "view")
                )
                row.addWidget(view_button)
                remove_button = QPushButton("Delete")
                set_button_icon(remove_button, "trash", color="#FFF7F7")
                remove_button.setObjectName("rowDelete")
                remove_button.setStyleSheet(RECORDER_ACTION_STYLES["delete"])
                remove_button.setToolTip("Delete this local recorder after confirmation")
                remove_button.clicked.connect(
                    lambda _checked=False, host=setup.host:
                    self._device_action(host, "remove")
                )
                row.addWidget(remove_button)
                self.devices_list.addWidget(card)
        self.devices_list.addStretch()
        self._update_bulk_bar()

    def _refresh_view_options(self) -> None:
        self.view_combo.blockSignals(True)
        self.view_combo.clear()
        self.view_combo.addItem("All cameras", None)
        for view in self._layouts.views:
            self.view_combo.addItem(view.name, view.id)
        index = self.view_combo.findData(self._custom_view_id)
        self.view_combo.setCurrentIndex(max(0, index))
        self.view_combo.blockSignals(False)
        self._refresh_preset_sidebar()

    def _select_sidebar_view(self, view_id):
        if self._inline_editor is not None:
            return
        if view_id is None:
            self._group_filter = None
            self._clear_sidebar_search()
            if self._custom_view_id is not None:
                self._choose_view(0)
            else:
                self.show_all_cameras()
        elif view_id != self._custom_view_id:
            self._set_custom_view(view_id)
            return
        self._refresh_view_options()

    def _toggle_preset_search(self, visible):
        self.preset_search_box.setVisible(visible)
        if visible:
            self.preset_search_box.setFocus()
        else:
            self.preset_search_box.clear()
            self.preset_search_button.setFocus()

    def _filter_preset_rows(self, *_args):
        query = self.preset_search_box.text().strip().casefold()
        matches = 0
        for index in range(self.preset_rows.count()):
            row = self.preset_rows.itemAt(index).widget()
            if isinstance(row, PresetActionRow):
                name = row.property("searchName")
                visible = name is None or query in str(name).casefold()
                row.setVisible(visible)
                matches += int(visible)
        if hasattr(self, "_preset_empty_hint"):
            hint = self._preset_empty_hint
            hint.setText("No presets found" if query else "No presets yet")
            hint.setVisible(not matches)
        self.preset_rows.activate()

    def _toggle_preset_selection(self):
        if self._inline_editor is not None:
            return
        self.preset_search_button.setChecked(False)
        self._preset_selection_mode = not self._preset_selection_mode
        self._selected_presets.clear()
        self._refresh_preset_sidebar()

    def _select_all_presets(self, checked):
        self._selected_presets = {v.id for v in self._layouts.views} if checked else set()
        for ident, check in self._preset_checks.items():
            check.blockSignals(True)
            check.setChecked(ident in self._selected_presets)
            check.blockSignals(False)
        self._sync_preset_selection()

    def _select_preset(self, ident, checked):
        if checked:
            self._selected_presets.add(ident)
        else:
            self._selected_presets.discard(ident)
        self._sync_preset_selection()

    def _sync_preset_selection(self):
        count = len(self._selected_presets)
        total = len(self._layouts.views)
        self.preset_select_all.blockSignals(True)
        self.preset_select_all.setTristate(0 < count < total)
        self.preset_select_all.setCheckState(
            Qt.CheckState.Checked if total and count == total else
            Qt.CheckState.PartiallyChecked if count else Qt.CheckState.Unchecked)
        self.preset_select_all.blockSignals(False)
        self.preset_select_all.setEnabled(bool(total))
        self.preset_bulk_delete.setText(f"Delete ({count})")
        self.preset_bulk_delete.setEnabled(bool(count))
        set_button_icon(self.preset_bulk_delete, "trash",
                        color="#F3B7BC" if count else "#6C7E8F", size=14)

    def _refresh_preset_sidebar(self):
        self.all_button.setText("All cameras")
        self.all_button.setToolTip(f"Show all {len(self._entries)} configured cameras")
        editor = self._inline_editor
        draft = editor if editor is not None and editor.is_new else None
        self.all_button.setChecked(self._custom_view_id is None and editor is None)
        # Detach the input before disposing sidebar rows. Its owner is the
        # editor session; refreshing the sidebar must not discard its text.
        focus_state = None
        if editor is not None:
            field = editor.name
            focus_state = (field.hasFocus(), field.cursorPosition(),
                           field.selectionStart(), len(field.selectedText()))
            field.removeEventFilter(self)
            field.setParent(editor)
            field.hide()
        self._draft_preset_label = None
        self._preset_name_input = None
        scroll_value = self.preset_scroll.verticalScrollBar().value()
        valid = {v.id for v in self._layouts.views}
        self._selected_presets.intersection_update(valid)
        if not valid:
            self._preset_selection_mode = False
        self.preset_select_button.setText("Cancel" if self._preset_selection_mode else "Select")
        set_button_icon(self.preset_select_button, "x" if self._preset_selection_mode else "select", size=14)
        self.preset_select_button.setEnabled(bool(valid) and self._inline_editor is None)
        self.preset_bulk_bar.setVisible(self._preset_selection_mode)
        self.preset_search_button.setEnabled(not self._preset_selection_mode and editor is None)
        self._preset_checks.clear()
        while self.preset_rows.count():
            item = self.preset_rows.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        for view in self._layouts.views:
            if editor is not None and not editor.is_new and view.id == editor.view.id:
                self._add_preset_name_row(editor)
                continue
            row = PresetActionRow(active=view.id == self._custom_view_id and editor is None)
            row.setProperty("searchName", view.name)
            row.setFixedHeight(40)
            line = QHBoxLayout(row)
            line.setContentsMargins(4, 4, 4, 4)
            line.setSpacing(4)
            if self._preset_selection_mode:
                check = SelectionCheckBox()
                check.setAccessibleName(f"Select {view.name}")
                check.setChecked(view.id in self._selected_presets)
                check.toggled.connect(lambda checked, ident=view.id: self._select_preset(ident, checked))
                self._preset_checks[view.id] = check
                line.addWidget(check)
            button = self._preset_name_button(view.name, view.id == self._custom_view_id and editor is None)
            button.clicked.connect(lambda _checked=False, ident=view.id: self._select_sidebar_view(ident))
            line.addWidget(button, 1)
            if not self._preset_selection_mode:
                edit = self._preset_action_button("edit", f"Edit {view.name}", "Edit preset")
                edit.clicked.connect(lambda _checked=False, ident=view.id: self.open_layout_editor(view_id=ident))
                line.addWidget(edit, 0, Qt.AlignmentFlag.AlignVCenter)
                delete = self._preset_action_button("trash", f"Delete {view.name}", "Delete preset")
                delete.clicked.connect(lambda _checked=False, ident=view.id: self._delete_presets({ident}))
                line.addWidget(delete, 0, Qt.AlignmentFlag.AlignVCenter)
                row.set_actions(edit, delete)
            row.setEnabled(editor is None)
            self.preset_rows.addWidget(row)
        if draft is not None:
            self._add_preset_name_row(draft)
        self.preset_rows.addStretch()
        self._preset_empty_hint = QLabel("No presets yet")
        self._preset_empty_hint.setObjectName("meta")
        self.preset_rows.insertWidget(self.preset_rows.count()-1, self._preset_empty_hint)
        self._filter_preset_rows()
        self._sync_preset_selection()
        self.preset_rows.activate()
        self.preset_scroll.verticalScrollBar().setValue(scroll_value)
        if editor is not None and self._preset_name_input is not None:
            field = self._preset_name_input
            self.preset_scroll.ensureWidgetVisible(field)
            if focus_state and focus_state[0]:
                field.setFocus()
                field.setCursorPosition(focus_state[1])
                if focus_state[2] >= 0:
                    field.setSelection(focus_state[2], focus_state[3])

    @staticmethod
    def _preset_name_button(name, active):
        button = QPushButton(name)
        button.setObjectName("presetName")
        button.setFixedHeight(32)
        button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        button.setMinimumWidth(0)
        button.setCheckable(True)
        button.setChecked(active)
        button.setToolTip(name)
        set_button_icon(button, "grid")
        return button

    @staticmethod
    def _preset_action_button(icon, accessible_name, tooltip):
        button = QPushButton()
        button.setObjectName({"edit": "presetEdit", "pencil-off": "presetCancel", "trash": "presetDelete"}[icon])
        button.setFixedSize(28,28)
        set_button_icon(button, icon, color="#F3B7BC" if icon == "trash" else "#DCEAF3", size=16)
        button.setAccessibleName(accessible_name)
        button.setToolTip(tooltip)
        button.setCursor(Qt.CursorShape.ArrowCursor)
        return button

    def _add_preset_name_row(self, editor):
        row = PresetActionRow(active=True)
        row.setFixedHeight(40)
        line = QHBoxLayout(row)
        line.setContentsMargins(10, 4, 4, 4)
        line.setSpacing(4)
        field = editor.name
        field.setStyleSheet("QLineEdit { color: #E4EFF5; background: #141C26; border: 1px solid #527A83; border-radius: 4px; padding: 3px 5px; min-height: 22px; max-height: 22px; } QLineEdit:focus { border: 1px solid #83CDBD; }")
        field.setFixedHeight(30)
        line.addWidget(field, 1, Qt.AlignmentFlag.AlignVCenter)
        field.show()
        # Replace the edit action in the same column without shifting the row.
        cancel = self._preset_action_button("pencil-off", "Cancel editing", "Cancel editing")
        cancel.clicked.connect(lambda: self._cancel_inline_preset())
        line.addWidget(cancel, 0, Qt.AlignmentFlag.AlignVCenter)
        # Keep deletion available in the editor, with explicit confirmation.
        delete = self._preset_action_button("trash", "Delete preset", "Delete preset")
        delete.clicked.connect(self._delete_inline_preset)
        line.addWidget(delete, 0, Qt.AlignmentFlag.AlignVCenter)
        self.preset_rows.addWidget(row)
        self._preset_name_input = field
        if editor.is_new:
            self._draft_preset_label = field

    @staticmethod
    def _preset_name_valid(editor, name):
        return bool(name) and not (
            (editor.is_new or name != editor.original.name)
            and any(v.id != editor.view.id and v.name.strip().casefold() == name.casefold()
                    for v in editor.library.views)
        )

    def _begin_preset_rename(self):
        editor = self._inline_editor
        if editor is None:
            return
        editor.name.setFocus()
        editor.name.selectAll()

    def _finish_preset_rename(self, *, cancel=False, focus=False):
        editor = self._inline_editor
        if editor is None:
            return
        field = editor.name
        name = editor.confirmed_name if cancel else field.text().strip()
        invalid = not cancel and not self._preset_name_valid(editor, name)
        if invalid and focus:
            self.info_label.setText("Enter a unique preset name.")
            field.setFocus()
            field.selectAll()
            return
        if invalid:
            name = editor.confirmed_name
        changed = field.text() != editor.confirmed_name
        editor.confirmed_name = name
        if field.text() != name:
            field.setText(name)
        field.deselect()
        if field.hasFocus():
            field.clearFocus()
        self._update_editor_heading()
        if invalid:
            self.info_label.setText("Invalid name; previous name restored.")
        elif changed or cancel or focus:
            self.info_label.clear()

    def _confirm_name_on_focus_out(self, editor):
        if self._inline_editor is editor and not editor.name.hasFocus():
            self._finish_preset_rename()

    def eventFilter(self, watched, event):
        if (watched is getattr(self, "preset_search_box", None)
                and event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape):
            self.preset_search_button.setChecked(False)
            return True
        editor = self._inline_editor
        if editor is not None:
            if watched is editor.name:
                if event.type() == QEvent.Type.KeyPress:
                    if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                        self._finish_preset_rename(focus=True)
                        return True
                    if event.key() == Qt.Key.Key_Escape:
                        self._finish_preset_rename(cancel=True)
                        return True
                elif event.type() == QEvent.Type.FocusOut:
                    QTimer.singleShot(0, lambda e=editor: self._confirm_name_on_focus_out(e))
            elif (event.type() == QEvent.Type.MouseButtonPress
                  and isinstance(watched, QWidget) and watched.window() is self
                  and (editor.name.hasFocus() or editor.name.text() != editor.confirmed_name)
                  and watched is not editor.save and watched is not editor.cancel
                  and watched.objectName() != "presetCancel"
                  and not editor.name.isAncestorOf(watched)):
                # Non-focusable canvas tiles must also finish name editing.
                # The input remains visible throughout the layout transaction.
                self._finish_preset_rename()
        return super().eventFilter(watched, event)

    def _delete_presets(self, ids):
        if self._inline_editor is not None:
            return
        ids = set(ids) & {v.id for v in self._layouts.views}
        if not ids:
            return
        names = [v.name for v in self._layouts.views if v.id in ids]
        detail = f"Delete {len(ids)} saved preset(s)?"
        if len(ids) == 1:
            detail = f'Delete "{names[0]}"?'
        detail += "\nOnly local layouts are removed. Cameras and recorders are unchanged."
        # Freeze navigation while the confirmation is open; do not interrupt live streams.
        self._editing_layout = True
        self._sync_rotation()
        try:
            if QMessageBox.question(self,"Delete presets?",detail,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            updated = self._layouts.clone()
            for ident in ids:
                updated.remove(ident)
            if updated.rotation_mode in ("presets", "once") and not updated.rotation_ids:
                updated.rotation_mode = "all"
            try:
                save_layouts(updated)
            except (OSError, ValueError):
                QMessageBox.warning(self,"Not deleted","Could not save changes. No presets were deleted.")
                return
            active_deleted = self._custom_view_id in ids
            self._layouts = updated
            self._selected_presets.clear()
            self._preset_selection_mode = False
            if active_deleted:
                self._choose_view(0)
            self._refresh_view_options()
            self.info_label.setText(f"Deleted {len(ids)} preset(s).")
        finally:
            self._editing_layout = False
            self._sync_rotation()

    def _choose_view(self, index: int) -> None:
        selected = self.view_combo.itemData(index)
        if selected:
            self._set_custom_view(selected)
        else:
            if self._custom_view_id is None:
                return
            was_playing = self._playing_profiles
            reuse = self._capture_view_streams()
            if reuse is None:
                self.stop_streams()
            self._custom_view_id = None
            self.layout_combo.setEnabled(True)
            self._group_filter = None
            self._slot_camera = {i: i for i in range(len(self._entries))}
            self.camera_count = len(self._entries)
            self.layout_combo.blockSignals(True)
            self.layout_combo.setCurrentIndex(max(0, self.layout_combo.findData(self._all_grid)))
            self.layout_combo.blockSignals(False)
            self.per_page = self._all_grid or self._auto_page_size(self.camera_count)
            self.page = 0
            self._single_slot = None
            self.back_button.hide()
            self.render_page()
            self._sync_rotation()
            if was_playing:
                self._resume_view_streams(reuse)

    def _custom_order(self) -> list[int]:
        view = self._layouts.get(self._custom_view_id)
        if view is None:
            return []
        identities = {
            camera_key(entry.nvr_group, entry.nvr_channel): i
            for i, entry in enumerate(self._entries)
            if entry.nvr_channel is not None
        }
        return [
            identities[key] for key in view.flatten()
            if key is not None and key in identities
        ]

    def _set_custom_view(self, view_id: str, *, resume: bool = True) -> None:
        view = self._layouts.get(view_id)
        if view is None:
            return
        was_playing = self._playing_profiles
        reuse = self._capture_view_streams() if resume else None
        if reuse is None:
            self.stop_streams()
        self._custom_view_id = view.id
        self._group_filter = None
        self._slot_camera = {
            i: camera for i, camera in enumerate(self._custom_order_with_empty())
            if camera is not None
        }
        self.camera_count = view.size * len(view.pages)
        self.per_page = view.size
        # Grid remains a direct operator choice even after rearranging cameras.
        self.layout_combo.blockSignals(True)
        grid_index = self.layout_combo.findData(view.size)
        if grid_index >= 0:
            self.layout_combo.setCurrentIndex(grid_index)
        self.layout_combo.blockSignals(False)
        self.layout_combo.setEnabled(True)
        self.page = 0
        self._single_slot = None
        self.back_button.hide()
        self._refresh_view_options()
        self.render_page()
        self._sync_rotation()
        if resume and was_playing:
            self._resume_view_streams(reuse)

    def _capture_view_streams(self):
        """Snapshot only for an explicit transition out of steady playback."""
        if (not self._playing_profiles or self._auto_session or self._retiring
                or not self._active or self._closing):
            return None
        return (quality_for_layout(self.per_page, self._single_slot is not None),
                {slot: self._camera_for_slot(slot) for slot in self._active},
                {slot: tile._image for slot, tile in self._visible_tiles.items()
                 if tile._live and tile._image is not None})

    def _resume_view_streams(self, snapshot) -> None:
        """Retain matching fresh streams without increasing the session budget."""
        if snapshot is None:
            self.play_imported_page()
            return
        old_quality, old_cameras, images = snapshot
        if old_quality != quality_for_layout(self.per_page, self._single_slot is not None):
            self.play_imported_page()
            return
        now = time.monotonic()
        destinations = {self._camera_for_slot(slot): slot for slot in self._visible_slots()
                        if self._camera_for_slot(slot) is not None}
        keep = {}
        for slot, camera in old_cameras.items():
            if camera not in destinations or slot not in images or slot in self._timing_out:
                continue
            health = self._frame_telemetry.health(slot, now)
            target = self._retry_targets.get(slot)
            worker = self._active[slot]
            if (not worker.isRunning() or health.age_s is None or health.age_s >= FRAME_STALE_SECONDS
                    or target is None or target[0] is None or target[0] != self._nvr_for(self._entries[camera])
                    or self._source_host(target[0], destinations[camera]) in self._auth_blocked_hosts):
                continue
            keep[slot] = destinations[camera]
        if not keep:
            self.play_imported_page()
            return
        # Remap all slot-indexed state atomically on the UI thread. Never
        # retain stale images, pending handshakes or failed camera sessions.
        for slot, worker in list(self._active.items()):
            if slot not in keep:
                worker.request_stop()
                self._retiring.add(worker)
        def remap(values):
            return {keep[slot]: value for slot, value in values.items() if slot in keep}
        self._frame_telemetry.remap(keep)
        self._soak.remap(keep)
        for name in ("_active", "_phases", "_started", "_last_status",
                     "_retry_attempts", "_retry_targets", "_retry_due", "_starting_hosts", "_first_frame_ms", "_queued_at", "_queue_ms"):
            setattr(self, name, remap(getattr(self, name)))
        self._timing_out.clear()
        self._connect_timer.stop()
        self._pending = []
        for old, new in keep.items():
            self._active[new].camera_index = new
            self._visible_tiles[new].show_frame(images[old])
        for slot in self._visible_slots():
            if slot in self._active:
                continue
            camera = self._camera_for_slot(slot)
            if camera is None:
                continue
            entry = self._entries[camera]
            if entry.nvr_channel is None or entry.nvr_group == "Ungrouped":
                self._visible_tiles[slot].show_status("NVR MAPPING MISSING")
                continue
            source = self._nvr_for(entry)
            if source is None:
                self._visible_tiles[slot].show_status("SET NVR LOGIN FIRST")
                continue
            self._pending.append(Assignment(slot, source, None))
            self._queued_at[slot] = now
            self._visible_tiles[slot].show_status("QUEUED · WAITING FOR CONNECTION")
        self._start_pending()
        self._update_info()

    def _custom_order_with_empty(self) -> list[int | None]:
        view = self._layouts.get(self._custom_view_id)
        if view is None:
            return []
        identities = {
            camera_key(entry.nvr_group, entry.nvr_channel): i
            for i, entry in enumerate(self._entries)
            if entry.nvr_channel is not None
        }
        return [identities.get(key) for key in view.flatten()]

    @staticmethod
    def _next_preset_name(library):
        used = {view.name.strip().casefold() for view in library.views}
        number = 1
        while f"preset {number}" in used:
            number += 1
        return f"Preset {number}"

    def open_layout_editor(self, *, blank=False, view_id=None) -> None:
        if self._inline_editor is not None:
            return
        if not self._entries:
            self.info_label.setText("Add a recorder before creating a preset.")
            return
        library = self._layouts.clone()
        view = library.get(view_id or self._custom_view_id or library.default_id)
        is_new = blank or view is None
        if is_new:
            try:
                view = library.new_view(self._next_preset_name(library), self.per_page if self.per_page in (4,9,16) else 16)
            except ValueError as exc:
                self.info_label.setText(str(exc))
                return
        if self._preset_selection_mode:
            self._preset_selection_mode = False
            self._selected_presets.clear()
            self._refresh_preset_sidebar()
        self._edit_resume = self._playing_profiles and not self._auto_session
        self._editing_layout = True
        self._sync_rotation()
        self.stop_streams()
        editor = InlinePresetEditor(library, view, self._entries, self._display_names,
                                    is_new=is_new)
        self._inline_editor = editor
        editor.save_requested.connect(self._save_inline_preset)
        editor.save_shortcut = QShortcut(QKeySequence.StandardKey.Save, editor)
        editor.save_shortcut.activated.connect(self._save_inline_preset)
        editor.edit_shortcuts = []
        for key, callback in (("Ctrl+Z",editor.undo_change),("Ctrl+Shift+Z",editor.redo_change),("F2",self._begin_preset_rename)):
            shortcut = QShortcut(QKeySequence(key),editor)
            shortcut.activated.connect(callback)
            editor.edit_shortcuts.append(shortcut)
        editor.changed.connect(self._update_editor_heading)
        editor.name.textChanged.connect(self._update_editor_heading)
        editor.cancel_requested.connect(self._cancel_inline_preset)
        editor.delete_requested.connect(self._delete_inline_preset)
        editor.duplicate_requested.connect(self._duplicate_inline_preset)
        self.content_stack.addWidget(editor)
        self.content_stack.setCurrentWidget(editor)
        # Match the actual monitor dimensions, not an independent editor theme.
        editor.toolbar.setFixedHeight(self.controls.height())
        editor.size.setFixedWidth(self.layout_combo.width())
        editor.footer.setFixedHeight(self.wall_footer.height())
        editor.layout().removeWidget(editor.toolbar)
        self.wall_outer.insertWidget(self.wall_outer.indexOf(self.content_stack), editor.toolbar)
        editor.toolbar.show()
        self.controls.hide()
        self.set_sources_collapsed(False)
        self.set_sidebar_section_collapsed("views", False)
        self.set_sidebar_section_collapsed("cameras", False)
        self.preset_search_button.setChecked(False)
        self._refresh_preset_sidebar()
        for widget in (self.all_button,self.preset_select_button,self.preset_bulk_bar,
                       self.sidebar_new_preset,self.devices_tab,self.connect_button,
                       self.stop_button,self.startup_toggle):
            widget.setEnabled(False)
        for widget in (self.startup_label,self.startup_toggle,self.connect_button,self.stop_button):
            widget.hide()
        self.monitor_heading.addWidget(editor.cancel)
        self.monitor_heading.addWidget(editor.save)
        editor.cancel.show()
        editor.save.show()
        self._update_editor_heading()
        self.info_label.clear()
        QApplication.instance().installEventFilter(self)
        if editor.is_new:
            editor.name.setFocus()
            editor.name.selectAll()
        else:
            editor.size.setFocus()

    def _update_editor_heading(self, *_args):
        editor = self._inline_editor
        if editor is None:
            return
        self.view_heading.setText(editor.name.text().strip() or "New preset")
        self.view_subheading.show()
        self.view_subheading.setText("Edit preset · " + ("Unsaved changes · " if editor.dirty() or editor.is_new else "") + "Auto rotation paused")

    def _close_inline_preset(self):
        editor = self._inline_editor
        if editor is None:
            return False
        resume = self._edit_resume
        self._edit_resume = False
        QApplication.instance().removeEventFilter(self)
        editor.save_shortcut.setEnabled(False)
        for shortcut in editor.edit_shortcuts:
            shortcut.setEnabled(False)
        self.wall_outer.removeWidget(editor.toolbar)
        editor.toolbar.setParent(editor)
        editor.toolbar.hide()
        for widget in (editor.cancel,editor.save):
            self.monitor_heading.removeWidget(widget)
            widget.setParent(editor)
            widget.hide()
        for widget in (self.startup_label,self.startup_toggle,self.connect_button,self.stop_button):
            widget.show()
        editor.name.removeEventFilter(self)
        editor.name.setParent(editor)
        editor.name.hide()
        self._inline_editor = None
        self._editing_layout = False
        self.content_stack.setCurrentWidget(self.live_content)
        self.content_stack.removeWidget(editor)
        editor.deleteLater()
        self.controls.show()
        for widget in (self.all_button,self.preset_select_button,self.preset_bulk_bar,
                       self.sidebar_new_preset,self.devices_tab,self.connect_button,
                       self.stop_button,self.startup_toggle):
            widget.setEnabled(True)
        self._refresh_preset_sidebar()
        return resume

    def _cancel_inline_preset(self, *, confirm=True):
        editor = self._inline_editor
        if editor is None:
            return
        if confirm and editor.dirty():
            if QMessageBox.question(self,"Discard changes?","Discard unsaved preset changes?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
        resume = self._close_inline_preset()
        self.render_page()
        self._sync_rotation()
        if resume:
            self.play_imported_page()

    def _save_inline_preset(self):
        editor = self._inline_editor
        if editor is None:
            return
        name = editor.name.text().strip()
        view = editor.view
        # Preserve unchanged legacy duplicate names, but never create a new duplicate.
        if not self._preset_name_valid(editor, name):
            self.info_label.setText("Enter a unique preset name.")
            editor.name.setFocus()
            editor.name.selectAll()
            return
        if not any(view.flatten()):
            self.info_label.setText("Assign at least one camera before saving.")
            return
        view.name = name
        if editor.startup.isChecked():
            editor.library.startup_id = view.id
            editor.library.default_id = view.id
        elif editor.library.startup_id == view.id:
            editor.library.startup_id = None
        try:
            save_layouts(editor.library)
        except (OSError, ValueError):
            self.info_label.setText("Could not save preset. Your draft is retained.")
            return
        self._layouts = editor.library
        target = view.id
        resume = self._close_inline_preset()
        self._set_custom_view(target, resume=False)
        if resume:
            self.play_imported_page()
        self.info_label.setText("Preset saved locally.")

    def _duplicate_inline_preset(self):
        editor = self._inline_editor
        if editor is None:
            return
        # Duplicate the current draft, retaining the original saved preset.
        library = self._layouts.clone()
        try:
            view = library.new_view("Untitled preset", editor.view.size)
        except ValueError as exc:
            self.info_label.setText(str(exc))
            return
        view.pages = [list(page) for page in editor.view.pages]
        duplicate_name = (editor.name.text().strip() + " copy")[:64]
        resume = self._close_inline_preset()
        self.open_layout_editor(blank=True)
        duplicate = self._inline_editor
        if duplicate is not None:
            duplicate.view.pages = view.pages
            duplicate.view.size = view.size
            duplicate.name.setText(duplicate_name)
            duplicate.name.setFocus()
            duplicate.name.selectAll()
            duplicate.render()
            self._edit_resume = resume

    def _delete_inline_preset(self):
        editor = self._inline_editor
        if editor is None:
            return
        if editor.is_new:
            detail = "Discard this unsaved preset? No saved presets will be removed."
        else:
            saved = self._layouts.get(editor.view.id)
            if saved is None:
                return
            detail = f'Delete "{saved.name}" and discard any unsaved changes?'
        detail += "\nOnly local layouts are affected. Cameras and recorders are unchanged."
        if QMessageBox.question(self, "Delete preset?", detail,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if editor.is_new:
            self._cancel_inline_preset(confirm=False)
            return
        updated = self._layouts.clone()
        updated.remove(editor.view.id)
        if updated.rotation_mode in ("presets", "once") and not updated.rotation_ids:
            updated.rotation_mode = "all"
        try:
            save_layouts(updated)
        except (OSError, ValueError):
            self.info_label.setText("Could not delete preset. Your draft is retained.")
            return
        deleted = editor.view.id
        self._layouts = updated
        resume = self._close_inline_preset()
        if self._custom_view_id == deleted:
            self._choose_view(0)
        else:
            self.render_page()
        self._refresh_view_options()
        self._sync_rotation()
        if resume:
            self.play_imported_page()
        self.info_label.setText("Preset deleted.")

    def _reconcile_custom_page(self, target: str, previous_page: int,
                               was_playing: bool) -> None:
        """Preserve worker objects when the same cameras move between tiles."""
        view = self._layouts.get(target)
        if view is None:
            return
        new_map = {
            slot: idx for slot, idx in enumerate(self._custom_order_with_empty())
            if idx is not None
        }
        old_map = dict(self._slot_camera)
        old_page_size = self.per_page
        old_page_slots = range(previous_page * old_page_size,
                               (previous_page + 1) * old_page_size)
        new_page = min(previous_page, len(view.pages) - 1)
        new_slots = range(new_page * view.size, (new_page + 1) * view.size)
        # If dimensions/pages differ, conservatively rebuild the wall.
        if old_page_size != view.size:
            self._set_custom_view(target, resume=was_playing)
            return
        original_workers = dict(self._active)
        original_images = {
            slot: tile._image for slot, tile in self._visible_tiles.items()
            if tile._image is not None
        }
        destinations = {
            index: slot for slot in new_slots
            if (index := new_map.get(slot)) is not None
        }
        keep = {
            old_slot: destinations[index]
            for old_slot, index in old_map.items()
            if old_slot in old_page_slots and index in destinations
            and old_slot in original_workers
        }
        for slot, worker in original_workers.items():
            if slot not in keep:
                worker.request_stop()
                self._retiring.add(worker)
        def remap(mapping):
            return {keep[key]: value for key, value in mapping.items() if key in keep}
        self._frame_telemetry.remap(keep)
        if hasattr(self, "_soak"):
            self._soak.remap(keep)
        self._starting_hosts = remap(self._starting_hosts)
        self._active = remap(self._active)
        self._phases = remap(self._phases)
        self._started = remap(self._started)
        self._first_frame_ms = remap(self._first_frame_ms)
        self._queued_at = remap(self._queued_at)
        self._queue_ms = remap(self._queue_ms)
        self._last_status = remap(self._last_status)
        self._retry_attempts = remap(self._retry_attempts)
        self._retry_targets = remap(self._retry_targets)
        self._retry_due = remap(self._retry_due)
        self._timing_out = {keep[slot] for slot in self._timing_out if slot in keep}
        # Pending workers have not started; update their destination without
        # opening a second session from the wrong camera after rearranging.
        if self._pending is not None:
            remapped_pending = []
            for item in self._pending:
                old_camera = old_map.get(item.slot)
                new_slot = destinations.get(old_camera)
                if new_slot is not None:
                    remapped_pending.append(
                        Assignment(new_slot, item.direct, item.fallback)
                    )
            self._pending = remapped_pending
        for old_slot, new_slot in keep.items():
            original_workers[old_slot].camera_index = new_slot
        self._slot_camera = new_map
        self.camera_count = view.size * len(view.pages)
        self.page = new_page
        self.render_page()
        for old_slot, new_slot in keep.items():
            tile = self._visible_tiles.get(new_slot)
            image = original_images.get(old_slot)
            if tile is not None and image is not None:
                tile.show_frame(image)
        if was_playing:
            # Start only newly assigned slots after retiring removed workers.
            missing = [slot for slot in new_slots
                       if slot in new_map and slot not in self._active
                       and not any(p.slot == slot for p in (self._pending or []))]
            new_assignments = []
            for slot in missing:
                source = self._nvr_for(self._entries[new_map[slot]])
                if source is not None:
                    new_assignments.append(Assignment(slot, source, None))
            if new_assignments:
                self._pending = new_assignments
                self._start_pending()
        self._sync_rotation()
        self._update_info()

    def swap_live_tiles(self, source_slot: int, target_slot: int) -> None:
        """Swap two positions on the visible wall, without restarting streams.

        On first drag from All cameras, derive a saved view from the current
        inventory order. No save or in-memory mutation happens on failure.
        """
        if (self._closing or self._single_slot is not None
                or source_slot == target_slot or self._auto_session
                or self._demo_count or self._retiring):
            return
        slots = set(self._visible_slots())
        if source_slot not in slots or target_slot not in slots:
            return
        if not self._entries:
            return
        proposed = self._layouts.clone()
        view_id = self._custom_view_id
        if view_id is None:
            grid_size = self.per_page
            count = (self.camera_count + grid_size - 1) // grid_size
            if count > MAX_PAGES:
                self.info_label.setText("Too many pages for a saved layout; select a larger Grid.")
                return
            try:
                view = proposed.new_view("My Wall", grid_size)
            except ValueError as exc:
                self.info_label.setText(str(exc))
                return
            identities = []
            for position in range(self.camera_count):
                idx = self._slot_camera.get(position)
                if idx is None or idx >= len(self._entries):
                    identities.append(None)
                    continue
                e = self._entries[idx]
                if e.nvr_channel is None:
                    self.info_label.setText(
                        "Cannot save layout without stable NVR channels."
                    )
                    return
                identities.append(camera_key(e.nvr_group, e.nvr_channel))
            view.pages = [
                identities[i:i + grid_size]
                + [None] * (grid_size - len(identities[i:i + grid_size]))
                for i in range(0, len(identities), grid_size)
            ]
            view_id = view.id
            proposed.default_id = view.id
        else:
            view = proposed.get(view_id)
            if view is None:
                return
        page_slots = view.flatten()
        page_slots[source_slot], page_slots[target_slot] = (
            page_slots[target_slot], page_slots[source_slot]
        )
        view.pages = [
            page_slots[i:i + view.size]
            for i in range(0, len(page_slots), view.size)
        ]
        try:
            save_layouts(proposed)
        except (OSError, ValueError) as exc:
            self.info_label.setText(f"Camera order was not saved: {exc}")
            return

        # Existing camera source and worker objects do not change on a swap.
        # The UI remaps their indices in-place to the new physical positions.
        old_images = {
            slot: tile._image for slot, tile in self._visible_tiles.items()
            if tile._image is not None
        }
        old_page = self.page
        self._layouts = proposed
        self._custom_view_id = view_id
        self.layout_combo.setEnabled(True)
        self._refresh_view_options()
        self._reconcile_custom_page(view_id, old_page, self._playing_profiles)
        for old_slot, new_slot in (
            (source_slot, target_slot), (target_slot, source_slot)
        ):
            image = old_images.get(old_slot)
            tile = self._visible_tiles.get(new_slot)
            if image is not None and tile is not None:
                tile.show_frame(image)
        for slot in (source_slot, target_slot):
            tile = self._visible_tiles.get(slot)
            if tile is not None:
                tile.flash_swap_saved()
        self.info_label.setText("Position saved · Drag another handle to swap")

    def _recorder_drag_preview(self, host: str) -> None:
        self.wall.set_recorder_drag_active(True)
        if self._single_slot is not None:
            self.wall_arrange_hint.setText(
                f"Drop {host} to replace this camera with its first channel"
            )
        else:
            self.wall_arrange_hint.setText(
                f"Drop {host} to fill {self.per_page} slots on this page"
            )

    def _end_inventory_drag(self) -> None:
        self.wall.set_recorder_drag_active(False)
        self._update_arrange_hint()

    def _update_arrange_hint(self) -> None:
        self.wall_arrange_hint.setText(
            "Drop a camera or recorder to replace this view · Saved automatically"
            if self._single_slot is not None
            else "Drag cameras to swap · Saved automatically"
        )

    def _editable_wall(self):
        """Build a copy of the current wall; no effects before atomic save."""
        if (self._closing or not self._entries
                or self._auto_session or self._demo_count or self._retiring):
            return None
        library = self._layouts.clone()
        view_id = self._custom_view_id
        if view_id is not None:
            view = library.get(view_id)
            return (library, view_id, view) if view is not None else None
        size = self.per_page
        slots = [
            self._slot_camera.get(i) for i in range(self.camera_count)
        ]
        if not slots or (len(slots) + size - 1) // size > MAX_PAGES:
            self.info_label.setText("Cannot save this wall; too many pages.")
            return None
        keys = []
        for index in slots:
            if index is None:
                keys.append(None)
                continue
            entry = self._entries[index]
            if entry.nvr_channel is None:
                self.info_label.setText("Camera is missing a valid NVR channel.")
                return None
            keys.append(camera_key(entry.nvr_group, entry.nvr_channel))
        try:
            view = library.new_view("My Wall", size)
        except ValueError as exc:
            self.info_label.setText(str(exc))
            return None
        view.pages = [
            keys[i:i + size] + [None] * (size - len(keys[i:i + size]))
            for i in range(0, len(keys), size)
        ]
        library.default_id = view.id
        return library, view.id, view

    def _focused_wall_slot(self) -> int | None:
        """Translate the focused inventory index back to its saved grid slot."""
        if self._single_slot is None:
            return None
        if self._custom_view_id is not None:
            view = self._layouts.get(self._custom_view_id)
            if view is None:
                return None
            entry = self._entries[self._single_slot]
            if entry.nvr_channel is None:
                return None
            key = camera_key(entry.nvr_group, entry.nvr_channel)
            try:
                return view.flatten().index(key)
            except ValueError:
                return None
        for slot, idx in self._slot_camera.items():
            if idx == self._single_slot:
                return slot
        return None

    def _commit_wall_assignment(self, library, view_id: str,
                                affected_slots: list[int], message: str) -> None:
        """Persist first, then reconcile only changed camera streams."""
        try:
            save_layouts(library)
        except (OSError, ValueError) as exc:
            self.info_label.setText(f"Camera order not saved: {exc}")
            return
        old_page = self.page
        was_playing = self._playing_profiles
        was_focused = self._single_slot is not None
        self._layouts = library
        self._custom_view_id = view_id
        self.layout_combo.setEnabled(True)
        self._refresh_view_options()
        if was_focused:
            # A focused tile is a global inventory index, not the grid slot.
            # Keep focused mode, replace only the current video, and leave
            # the saved return-to-grid context intact.
            view = self._layouts.get(view_id)
            identities = {
                camera_key(e.nvr_group, e.nvr_channel): i
                for i, e in enumerate(self._entries)
                if e.nvr_channel is not None
            }
            self._slot_camera = {
                position: identities[key]
                for position, key in enumerate(view.flatten())
                if key in identities
            }
            self.camera_count = len(view.pages) * view.size
            target = affected_slots[0]
            new_camera = self._slot_camera.get(target)
            if new_camera is None:
                return
            self.stop_streams()
            self._single_slot = new_camera
            self.page = target // view.size
            self.render_page()
            if was_playing:
                self.play_imported_page()
            self._sync_rotation()
        else:
            self._reconcile_custom_page(view_id, old_page, was_playing)
        for slot in affected_slots:
            tile = self._visible_tiles.get(slot)
            if tile:
                tile.flash_swap_saved()
        self.info_label.setText(message)

    def assign_sidebar_camera(self, camera_index: int, target_slot: int) -> None:
        """Drag a source-list camera onto a tile: move, never duplicate."""
        if (type(camera_index) is not int or camera_index < 0
                or camera_index >= len(self._entries)):
            return
        if self._single_slot is not None:
            focused_slot = self._focused_wall_slot()
            if focused_slot is None or target_slot != self._single_slot:
                return
            target_slot = focused_slot
        elif not (self.page * self.per_page <= target_slot <
                  (self.page + 1) * self.per_page):
            return
        editable = self._editable_wall()
        if editable is None:
            return
        library, view_id, view = editable
        entry = self._entries[camera_index]
        key = camera_key(entry.nvr_group, entry.nvr_channel)
        keys = view.flatten()
        if target_slot >= len(keys):
            return
        if keys[target_slot] == key:
            return
        changed = [target_slot]
        for slot, existing in enumerate(keys):
            if existing == key and slot != target_slot:
                keys[slot] = None
                changed.append(slot)
        keys[target_slot] = key
        view.pages = [
            keys[i:i + view.size] for i in range(0, len(keys), view.size)
        ]
        self._commit_wall_assignment(
            library, view_id, changed,
            f"Position saved · {self._display_names.camera_name(entry.nvr_group, entry.nvr_channel, entry.name)} assigned to slot "
            f"{target_slot % self.per_page + 1:02d}"
        )

    def fill_wall_from_recorder(self, host: str) -> None:
        """Replace visible page, or a single camera while focused 1x1."""
        if not isinstance(host, str):
            return
        if self._single_slot is not None:
            entries = sorted(
                (e for e in self._entries
                 if e.nvr_group == host and e.nvr_channel is not None),
                key=lambda e: e.nvr_channel,
            )
            if not entries:
                return
            entry = entries[0]
            camera_index = next(
                (i for i, item in enumerate(self._entries)
                 if item.nvr_group == entry.nvr_group
                 and item.nvr_channel == entry.nvr_channel), None
            )
            if camera_index is not None:
                self.assign_sidebar_camera(camera_index, self._single_slot)
            return
        entries = sorted(
            (e for e in self._entries if e.nvr_group == host
             and e.nvr_channel is not None),
            key=lambda e: e.nvr_channel,
        )
        if not entries:
            return
        editable = self._editable_wall()
        if editable is None:
            return
        library, view_id, view = editable
        start = self.page * view.size
        end = start + view.size
        keys = view.flatten()
        new_page = [
            camera_key(e.nvr_group, e.nvr_channel)
            for e in entries[:view.size]
        ]
        new_page += [None] * (view.size - len(new_page))
        if keys[start:end] == new_page:
            return
        used = set(key for key in new_page if key is not None)
        for i, key in enumerate(keys):
            if i < start or i >= end:
                if key in used:
                    keys[i] = None
        keys[start:end] = new_page
        view.pages = [
            keys[i:i + view.size] for i in range(0, len(keys), view.size)
        ]
        self._commit_wall_assignment(
            library, view_id, list(range(start, end)),
            f"Position saved · {len(entries[:view.size])} cameras from "
            f"{host} assigned to this page"
        )

    def _auto_page_size(self, camera_count: int) -> int:
        # Auto fits up to 4x4 (16 live tiles), then paginates.
        if camera_count <= 1:
            return 1
        if camera_count <= 4:
            return 4
        if camera_count <= 9:
            return 9
        return 16

    def _apply_auto_layout(self) -> None:
        if self.layout_combo.currentData() is None:
            self.per_page = self._auto_page_size(self.camera_count)

    def _total_pages(self) -> int:
        return page_count(self.camera_count, self.per_page)

    def _visible_slots(self) -> list[int]:
        start = self.page * self.per_page
        end = min(start+self.per_page, self.camera_count)
        if self._single_slot is not None:
            return [self._single_slot]
        return list(range(start, end))

    def _camera_for_slot(self, slot: int) -> int | None:
        if not self._entries:
            return slot if self._demo_count and slot < self.camera_count else None
        # A focused camera uses the full recorder inventory index even if the
        # grid was filtered to one NVR. Arrows/rotation can cross recorders.
        if self._single_slot is not None:
            return slot if 0 <= slot < len(self._entries) else None
        return self._slot_camera.get(slot)

    def _focus_camera_count(self) -> int:
        if self._custom_view_id is not None:
            return len(self._custom_order())
        return len(self._entries) if self._entries else self.camera_count

    def _focus_order_position(self) -> int:
        if self._custom_view_id is not None and self._single_slot is not None:
            ordered = self._custom_order()
            if self._single_slot in ordered:
                return ordered.index(self._single_slot)
        return self._single_slot or 0

    def _live_tile(self, position: int, slot: int) -> CameraTile:
        """Reuse at most 16 live widgets; reconnect signals only on creation."""
        if position == len(self._tile_pool):
            tile = CameraTile(slot, self.wall)
            tile.clicked.connect(self.toggle_single)
            tile.swap_requested.connect(self.swap_live_tiles)
            tile.source_camera_dropped.connect(self.assign_sidebar_camera)
            tile.source_recorder_dropped.connect(
                lambda _slot, host: self.fill_wall_from_recorder(host)
            )
            self._tile_pool.append(tile)
        tile = self._tile_pool[position]
        tile.slot = slot
        tile._press_position = None
        tile._drag_started = False
        tile.outline.set_highlighted(False)
        tile.outline.set_drop_target(False)
        tile.outline._flash_timer.stop()
        tile.outline._end_flash()
        return tile

    def render_page(self) -> None:
        view = self._layouts.get(self._custom_view_id)
        self.view_heading.setText(view.name if view else "All cameras")
        self.view_subheading.setText("Focused camera" if self._single_slot is not None else "")
        self.view_subheading.setVisible(self._single_slot is not None)
        self._update_arrange_hint()
        while self.grid.count():
            item = self.grid.takeAt(0)
            if widget := item.widget():
                widget.hide()
                if widget in self._tile_pool:
                    widget.show_status("NOT CONNECTED")
                else:
                    widget.setParent(None)
                    widget.deleteLater()
        self.tiles.clear()
        self._visible_tiles.clear()
        for i in range(max(4, self.grid.rowCount(), self.grid.columnCount())):
            self.grid.setRowStretch(i, 0)
            self.grid.setColumnStretch(i, 0)
        if not self._entries and os.environ.get("CAMWALL_DEV_MODE") != "1":
            welcome = QWidget()
            welcome.setObjectName("emptyState")
            welcome.setStyleSheet(
                "QWidget#emptyState { background: #13202e; border-radius: 10px; }"
            )
            welcome_layout = QVBoxLayout(welcome)
            welcome_layout.addStretch()
            heading = QLabel("Welcome to CamWall")
            heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
            heading.setStyleSheet("font-size: 25px; font-weight: bold;")
            welcome_layout.addWidget(heading)
            description = QLabel(
                "Add an NVR to display its cameras.\n"
                "Enter the NVR address, login and channel range to get started.\n"
                "No connection starts until you click Connect."
            )
            description.setAlignment(Qt.AlignmentFlag.AlignCenter)
            description.setStyleSheet("font-size: 14px; color: #c9d6e2;")
            welcome_layout.addWidget(description)
            start_button = QPushButton("Add your first NVR")
            set_button_icon(start_button, "plus", color="#FFFFFF")
            start_button.setMinimumHeight(42)
            start_button.setMaximumWidth(250)
            start_button.setStyleSheet(
                "QPushButton { background: #2d78a7; color: white; border-radius: 6px; }"
            )
            start_button.clicked.connect(self.add_nvr)
            welcome_layout.addWidget(
                start_button, alignment=Qt.AlignmentFlag.AlignHCenter
            )
            welcome_layout.addStretch()
            self.grid.addWidget(welcome, 0, 0)
            self.page_label.setText("01 / 01")
            self.prev_button.setEnabled(False)
            self.next_button.setEnabled(False)
            return
        slots = self._visible_slots()
        side = 1 if self._single_slot is not None else math.isqrt(self.per_page)
        for i in range(side):
            self.grid.setRowStretch(i, 1)
            self.grid.setColumnStretch(i, 1)
        for i, slot in enumerate(slots):
            camera_idx = self._camera_for_slot(slot)
            tile = self._live_tile(i, slot)
            if camera_idx is not None:
                entry = self._entries[camera_idx] if self._entries else None
                name = (
                    self._display_names.camera_name(
                        entry.nvr_group, entry.nvr_channel, entry.name
                    ) if entry and entry.nvr_channel is not None else (
                        entry.name if entry else None
                    )
                )
                channel = entry.nvr_channel if entry else None
                tile.set_camera(channel or camera_idx + 1, name, host=entry.nvr_group if entry else "", channel=channel)
            else:
                # A saved layout must retain its physical slot even if that
                # recorder/channel was later removed from the inventory.
                stored_key = None
                if self._custom_view_id is not None:
                    view = self._layouts.get(self._custom_view_id)
                    positions = view.flatten() if view is not None else []
                    if 0 <= slot < len(positions):
                        stored_key = positions[slot]
                if stored_key is not None:
                    from .layout_store import parse_camera_key
                    host, channel = parse_camera_key(stored_key)
                    tile.set_camera(None, f"Channel {channel:02d}", host=host, channel=channel)
                    tile.show_status("UNAVAILABLE · CAMERA NOT IN INVENTORY")
                else:
                    tile.set_camera(None)
            tile.set_live_drag_enabled(
                self._single_slot is None and bool(self._entries),
                source_drop=bool(self._entries),
            )
            self.grid.addWidget(tile, i//side, i%side)
            tile.show()
            self.tiles.append(tile)
            self._visible_tiles[slot] = tile
        # Complete rectangular grid on partially filled last page.
        if self._single_slot is None:
            for i in range(len(slots), self.per_page):
                tile = self._live_tile(i, self.page*self.per_page+i)
                tile.set_camera(None)
                tile.set_live_drag_enabled(bool(self._entries))
                self.grid.addWidget(tile, i//side, i%side)
                tile.show()
                self.tiles.append(tile)
        if self._single_slot is not None:
            # While focused, arrows navigate cameras, not grid pages.
            self.page_label.setText(
                f"{self._focus_order_position() + 1:02d} / {self._focus_camera_count():02d}"
            )
            self.prev_button.setToolTip("Previous camera")
            self.next_button.setToolTip("Next camera")
            self.prev_button.setAccessibleName("Previous camera")
            self.next_button.setAccessibleName("Next camera")
            self.prev_button.setEnabled(self._focus_camera_count() > 1)
            self.next_button.setEnabled(self._focus_camera_count() > 1)
        else:
            self.page_label.setText(
                f"{self.page+1:02d} / {self._total_pages():02d}"
            )
            self.prev_button.setToolTip("Previous page")
            self.next_button.setToolTip("Next page")
            self.prev_button.setAccessibleName("Previous page")
            self.next_button.setAccessibleName("Next page")
            self.prev_button.setEnabled(self.page > 0)
            self.next_button.setEnabled(self.page + 1 < self._total_pages())

    def _load_entries(self, entries: list[CameraEntry]) -> None:
        self.stop_streams()
        self._nvr_logins.clear()
        self._entries = entries
        self.camera_count = len(entries)
        self._apply_auto_layout()
        self._slot_camera = {i: i for i in range(len(entries))}
        self._group_filter = None
        self._clear_sidebar_search()
        self.slots_spin.blockSignals(True)
        self.slots_spin.setRange(1, max(1000, len(entries)))
        self.slots_spin.setValue(len(entries))
        self.slots_spin.setEnabled(False)
        self.slots_spin.setVisible(False)
        self.demo_slots_label.setVisible(False)
        for button in self.demo_buttons:
            button.setVisible(os.environ.get("CAMWALL_DEV_MODE") == "1")
        self.slots_spin.blockSignals(False)
        self.page = 0
        self._single_slot = None
        self._focus_return_page = None
        self._focus_return_demo_count = 0
        self.back_button.hide()
        self.tree.populate(entries, self._display_names)
        self._refresh_view_options()
        # With a single recorder, the reset button is redundant: search has
        # a clear action and users can still click its recorder group.
        self.all_button.show()
        self.render_page()
        self._sync_rotation()
        self._refresh_devices()
        self._switch_view("monitor")
        self._update_info()
        self.info_label.clear()
        if self._custom_view_id is not None:
            self._set_custom_view(self._custom_view_id, resume=False)

    def _rebuild_recorder_inventory(
        self, profiles: list[NVRSetup], logins: dict[str, NVRConfig]
    ) -> None:
        """Replace the local inventory safely, stopping any existing streams."""
        self._saved_nvrs = profiles
        entries = [entry for profile in profiles for entry in profile.entries()]
        self._load_entries(entries)
        self._nvr_logins.update(logins)
        self._selected_hosts.intersection_update(p.host for p in profiles)
        self._refresh_devices()
        # Editing a recorder should keep the operator in Recorders.
        self._switch_view("devices")

    def _restore_saved_nvrs(self) -> None:
        profiles = load_profiles()
        if not profiles:
            return
        logins = {}
        for setup in profiles:
            username, password = "", ""
            if setup.remember_password:
                try:
                    restored = credential_store.recall(setup.host)
                    if restored is not None:
                        username, password = restored
                except credential_store.CredentialUnavailable:
                    pass
            logins[setup.host] = NVRConfig(setup.protocol, username, password)
        self._rebuild_recorder_inventory(profiles, logins)
        self.info_label.setText(
            "Recorders restored. Edit a recorder if its login is missing."
        )

    def _prepare_remembered_profile(self, setup: NVRSetup) -> NVRSetup:
        """Save only when explicitly requested; fail closed if vault is unavailable."""
        if setup.remember_password:
            try:
                credential_store.remember(
                    setup.host, setup.username, setup.password
                )
            except credential_store.CredentialUnavailable as exc:
                QMessageBox.warning(
                    self, "Password not saved",
                    f"{exc} The password will be used only in this session."
                )
                setup = replace(setup, remember_password=False)
        return setup

    def export_inventory(self, kind: str) -> None:
        encrypted = kind == "backup"
        if kind != "template" and not self._saved_nvrs:
            QMessageBox.information(self, "Export", "No recorders to export.")
            return
        if encrypted:
            answer = QMessageBox.question(self, "Encrypted backup",
                "Include currently available NVR credentials in a passphrase-protected file? "
                "Keep the backup and passphrase private.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
            password = backup_passphrase(self, exporting=True)
            if password is None:
                return
        extension = ".camwall" if encrypted else ".xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "Export inventory",
            ("CamWall_Template" if kind == "template" else "CamWall_Inventory") + extension,
            "CamWall backup (*.camwall)" if encrypted else "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(extension):
            path += extension
        try:
            inventory = None if kind == "template" else current_inventory(
                self._saved_nvrs, self._nvr_logins, self._display_names,
                credentials=encrypted)
            if encrypted:
                write_backup(path, inventory, password)
            else:
                write_excel(path, inventory)
        except Exception:
            QMessageBox.warning(self, "Export failed", "Could not write inventory file.")
            return
        QMessageBox.information(self, "Export complete", "Inventory file saved.")

    def import_inventory(self) -> None:
        dialog = ImportDialog(self, template_callback=lambda: self.export_workspace_excel(template=True))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        path = dialog.path
        try:
            if path.lower().endswith(".camwall") and is_workspace_file(path):
                self.import_workspace(path)
                return
            if path.lower().endswith(".camwall") and is_encrypted_workspace(path):
                password = backup_passphrase(self)
                if password is not None:
                    self.import_workspace(path, passphrase=password)
                return
            if path.lower().endswith(".camwall"):
                password = backup_passphrase(self)
                if password is None:
                    return
                inventory = read_backup(path, password)
            elif is_workspace_excel(path):
                self.import_workspace(path, excel=True)
                return
            else:
                inventory = read_excel(path)
            # Validate the complete merged inventory before asking to commit.
            merge_inventory(inventory, self._saved_nvrs, self._nvr_logins,
                            self._display_names)
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid inventory", str(exc))
            return
        except Exception:
            QMessageBox.warning(self, "Import failed", "Could not read inventory file.")
            return
        accepted, remember = confirm_import(self, inventory, self._saved_nvrs)
        if not accepted:
            return
        self._apply_inventory_import(inventory, remember)

    def open_export_dialog(self):
        dialog = ExportDialog(self, has_recorders=bool(self._saved_nvrs))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        recorders, presets, credentials = dialog.selection()
        self.export_workspace_excel(include_inventory=recorders, include_layouts=presets,
                                    include_credentials=credentials)

    def export_workspace(self, include_inventory=True, include_layouts=True, encrypted=False):
        if self._inline_editor is not None:
            return
        if encrypted:
            password = backup_passphrase(self, exporting=True)
            if password is None:
                return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export workspace",
            "CamWall_Workspace.camwall" if include_inventory else "CamWall_Presets.camwall",
            "CamWall workspace (*.camwall)")
        if not path:
            return
        if not path.lower().endswith(".camwall"):
            path += ".camwall"
        try:
            workspace = build_workspace(self._saved_nvrs, self._display_names,
                                        self._layouts, include_inventory=include_inventory, include_layouts=include_layouts)
            if encrypted:
                workspace.inventory = current_inventory(
                    self._saved_nvrs, self._nvr_logins, self._display_names, credentials=True)
                write_encrypted_workspace(path, workspace, password)
            else:
                write_workspace(path, workspace)
        except (OSError, ValueError):
            QMessageBox.warning(self, "Export failed", "Could not write workspace file.")
            return
        QMessageBox.information(self, "Export complete",
                                "Encrypted workspace saved." if encrypted else "Workspace saved. Login credentials are not included.")

    def export_workspace_excel(self, template=False, include_inventory=True, include_layouts=True, include_credentials=False):
        if self._inline_editor is not None:
            return
        include_credentials = bool(include_credentials and include_inventory and not template)
        suggested = "CamWall_Template.xlsx" if template else "CamWall_Workspace.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Excel workspace", suggested, "Excel workbook (*.xlsx)")
        if not path:
            return
        try:
            workspace = build_workspace(
                [] if template else self._saved_nvrs, self._display_names,
                LayoutLibrary() if template else self._layouts,
                include_inventory=include_inventory, include_layouts=include_layouts)
            if include_credentials:
                workspace.inventory = current_inventory(
                    self._saved_nvrs, self._nvr_logins, self._display_names, credentials=True)
        except ValueError:
            QMessageBox.warning(self, "Invalid configuration",
                                "Recorder or preset data is invalid. Check the configuration before exporting.")
            return
        while path:
            if not path.lower().endswith(".xlsx"):
                path += ".xlsx"
            try:
                write_workspace_excel(path, workspace, include_credentials=include_credentials)
                break
            except OSError as exc:
                choice = export_file_recovery(self, exc)
                if choice == "retry":
                    continue
                if choice == "save_as":
                    path, _ = QFileDialog.getSaveFileName(
                        self, "Save Excel workspace as", path, "Excel workbook (*.xlsx)")
                    continue
                return
            except ValueError:
                QMessageBox.warning(self, "Invalid configuration",
                                    "Recorder or preset data cannot be represented in Excel.")
                return
        if not path:
            return
        QMessageBox.information(self, "Export complete",
                                "Excel workspace saved with available login credentials. Keep the file private."
                                if include_credentials else "Excel workspace saved. Login credentials are not included.")

    def import_workspace(self, path, *, excel=False, passphrase=None):
        if self._inline_editor is not None:
            return False
        try:
            workspace = (read_encrypted_workspace(path, passphrase) if passphrase is not None
                         else read_workspace_excel(path, allow_credentials=True) if excel else read_workspace(path))
            plan = plan_merge(workspace, self._saved_nvrs, self._nvr_logins,
                              self._display_names, self._layouts, allow_credentials=excel or passphrase is not None)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Invalid workspace", str(exc))
            return False
        accepted, remember = review_workspace(self, path, workspace, plan, self._saved_nvrs,
                                self._display_names, self._layouts, encrypted=passphrase is not None)
        if not accepted:
            return False
        try:
            commit_merge(plan)
        except (OSError, ValueError):
            QMessageBox.warning(self, "Import failed", "Could not save workspace. Check local storage and backups.")
            return False
        saved_count = 0
        failures = 0
        if remember:
            updated = []
            for profile in plan.profiles:
                if profile.host in plan.supplied:
                    try:
                        login = plan.logins[profile.host]
                        credential_store.remember(profile.host, login.username, login.password)
                        profile = replace(profile, remember_password=True)
                        saved_count += 1
                    except credential_store.CredentialUnavailable:
                        failures += 1
                updated.append(profile)
            try:
                save_profiles(updated)
                plan.profiles = updated
            except (OSError, ValueError):
                failures += saved_count
                saved_count = 0
        self._layouts = plan.layouts
        self._display_names = plan.names
        for host in plan.changed:
            self._trusted_startup_hosts.discard(host)
            self._verified_channels.pop(host, None)
        self._session_live_channels = {pair for pair in self._session_live_channels
                                       if pair[0] not in plan.changed}
        self.rotate_button.setChecked(False)
        self.rotate_interval_combo.blockSignals(True)
        self.rotate_interval_combo.setCurrentIndex(
            self.rotate_interval_combo.findData(plan.layouts.rotation_minutes))
        self.rotate_interval_combo.blockSignals(False)
        self.timer.setInterval(plan.layouts.rotation_minutes * 60000)
        self._rebuild_recorder_inventory(plan.profiles, plan.logins)
        try:
            save_verified_hosts(self._trusted_startup_hosts)
            save_verified_channels(self._verified_channels)
        except OSError:
            QMessageBox.warning(self, "Verification settings", "Workspace saved; verification settings could not be updated.")
        self._sync_rotation()
        if failures:
            QMessageBox.warning(self, "Some logins not saved",
                "Some imported logins could not be saved securely. They remain available "
                "for this session; check the credential vault before restarting.")
        message = "Workspace imported. Click Connect to start live view."
        if plan.supplied:
            message += f"\n\nSaved logins: {saved_count}/{len(plan.supplied)}. "
            if saved_count < len(plan.supplied):
                message += "Unsaved logins are session-only."
            else:
                message += "Logins will be restored after restart."
        QMessageBox.information(self, "Import complete", message)
        return True

    def _apply_inventory_import(self, inventory, remember=False):
        old_profiles = list(self._saved_nvrs)
        old_names = self._display_names
        profiles, logins, names, changed, supplied = merge_inventory(
            inventory, old_profiles, self._nvr_logins, old_names, remember)
        # Commit local data before touching credential vault. Roll back the
        # names file if writing profiles fails; no stream changes on failure.
        # Temporarily mark newly supplied credentials session-only.
        profiles = [replace(p, remember_password=False) if p.host in supplied
                    else p for p in profiles]
        try:
            save_names(names)
            try:
                save_profiles(profiles)
            except (OSError, ValueError):
                save_names(old_names)
                raise
        except (OSError, ValueError):
            QMessageBox.warning(self, "Import failed", "Could not save local inventory. Check storage.")
            return False
        failures = 0
        previously_saved = {p.host for p in old_profiles if p.remember_password}
        if not remember:
            for host in supplied & previously_saved:
                try:
                    credential_store.forget(host)
                except credential_store.CredentialUnavailable:
                    failures += 1
        if remember:
            updated = []
            for p in profiles:
                if p.host in supplied:
                    try:
                        credential_store.remember(p.host, logins[p.host].username,
                                                  logins[p.host].password)
                        p = replace(p, remember_password=True)
                    except credential_store.CredentialUnavailable:
                        failures += 1
                updated.append(p)
            try:
                save_profiles(updated)
                profiles = updated
            except (OSError, ValueError):
                failures += 1
        # Invalidate prior first-frame verification whenever connections change.
        for host in changed:
            self._trusted_startup_hosts.discard(host)
            self._verified_channels.pop(host, None)
        self._session_live_channels = {pair for pair in self._session_live_channels
                                       if pair[0] not in changed}
        try:
            save_verified_channels(self._verified_channels)
            save_verified_hosts(self._trusted_startup_hosts)
        except OSError:
            failures += 1
        self._display_names = names
        self._rebuild_recorder_inventory(profiles, logins)
        if failures:
            QMessageBox.warning(self, "Import complete with warnings",
                "Some credential or verification settings could not be saved. "
                "Check recorder credentials before restarting.")
        self.info_label.setText("Inventory imported · Click Connect to watch.")
        QMessageBox.information(self, "Import complete",
            f"{len(profiles)} recorders · {sum(p.channel_count for p in profiles)} cameras. "
            "Click Connect to start live view.")
        return True

    def add_nvr(self) -> None:
        dialog = AddNVRDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        setup = dialog.get_setup()
        if any(item.host == setup.host for item in self._saved_nvrs):
            QMessageBox.warning(self, "Already added", "That NVR is already listed.")
            return
        if sum(p.channel_count for p in self._saved_nvrs) + setup.channel_count > MAX_CAMERAS:
            QMessageBox.warning(self, "Too many channels", "Maximum 1000 channels.")
            return
        setup = self._prepare_remembered_profile(setup)
        new_profiles = [*self._saved_nvrs, setup]
        try:
            save_profiles(new_profiles)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Not saved", f"Could not save NVR: {exc}")
            return
        logins = dict(self._nvr_logins)
        logins[setup.host] = setup.login()
        self._rebuild_recorder_inventory(new_profiles, logins)
        self.info_label.setText("Recorder added. Click Connect to start live view.")

    def edit_nvr(self, host: str) -> None:
        old = next((p for p in self._saved_nvrs if p.host == host), None)
        if old is None:
            return
        config = self._nvr_logins.get(host)
        editable = replace(
            old,
            username=config.username if config and config.username
            else (old.username if old.username != "session-only" else ""),
            password=config.password if config else "",
        )
        dialog = AddNVRDialog(self, existing=editable)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        setup = dialog.get_setup()
        if any(p.host == setup.host and p.host != host for p in self._saved_nvrs):
            QMessageBox.warning(self, "Duplicate address", "That NVR already exists.")
            return
        total = sum(
            p.channel_count if p.host != host else setup.channel_count
            for p in self._saved_nvrs
        )
        if total > MAX_CAMERAS:
            QMessageBox.warning(self, "Too many channels", "Maximum 1000 channels.")
            return
        setup = self._prepare_remembered_profile(setup)
        # Profile changes invalidate previous stream verification, including
        # a password change for the same host.
        self._trusted_startup_hosts.discard(host)
        self._trusted_startup_hosts.discard(setup.host)
        self._verified_channels.pop(host, None)
        self._verified_channels.pop(setup.host, None)
        self._session_live_channels = {
            pair for pair in self._session_live_channels
            if pair[0] not in (host, setup.host)
        }
        try:
            save_verified_channels(self._verified_channels)
            save_verified_hosts(self._trusted_startup_hosts)
        except OSError:
            pass
        new_profiles = [
            setup if p.host == host else p for p in self._saved_nvrs
        ]
        try:
            save_profiles(new_profiles)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Not saved", f"Could not update NVR: {exc}")
            return
        logins = dict(self._nvr_logins)
        logins.pop(host, None)
        logins[setup.host] = setup.login()
        self._rebuild_recorder_inventory(new_profiles, logins)
        if old.remember_password and (host != setup.host or not setup.remember_password):
            try:
                credential_store.forget(host)
            except credential_store.CredentialUnavailable as exc:
                QMessageBox.warning(
                    self, "Credential cleanup",
                    f"{exc} Remove the old entry from your system credential manager."
                )
        self.info_label.setText("Recorder settings saved locally.")

    def _remove_hosts(self, hosts: set[str]) -> None:
        hosts = {p.host for p in self._saved_nvrs if p.host in hosts}
        if not hosts:
            return
        count = len(hosts)
        answer = QMessageBox.question(
            self, "Delete recorders",
            f"Delete {count} selected recorder{'s' if count != 1 else ''} "
            "and their local channel lists? No NVR settings will be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        removed = [p for p in self._saved_nvrs if p.host in hosts]
        remaining = [p for p in self._saved_nvrs if p.host not in hosts]
        try:
            save_profiles(remaining)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Delete failed", f"Could not save changes: {exc}")
            return
        logins = {host: cfg for host, cfg in self._nvr_logins.items()
                  if host not in hosts}
        self._selected_hosts.difference_update(hosts)
        self._rebuild_recorder_inventory(remaining, logins)
        cleanup_failed = 0
        for profile in removed:
            if profile.remember_password:
                try:
                    credential_store.forget(profile.host)
                except credential_store.CredentialUnavailable:
                    cleanup_failed += 1
        if cleanup_failed:
            QMessageBox.warning(
                self, "Credential cleanup incomplete",
                "Some stored passwords could not be removed from the operating "
                "system credential manager. Please remove them manually."
            )
        self.info_label.setText(f"Deleted {count} recorder(s) locally.")

    def remove_nvr(self) -> None:
        item = self.tree.currentItem()
        host = (
            self._selected_device
            or (item.data(0, Qt.ItemDataRole.UserRole + 1) if item else None)
        )
        if host:
            self._remove_hosts({host})

    def set_nvr_login(self) -> None:
        item = self.tree.currentItem()
        host = (
            self._selected_device
            or (item.data(0, Qt.ItemDataRole.UserRole + 1) if item else None)
        )
        if host:
            self.edit_nvr(host)

    def _filter_visible_indices(self) -> list[int]:
        # Explicit recorder selection alone controls the live wall.
        return [i for i, entry in enumerate(self._entries)
                if self._group_filter is None or entry.nvr_group == self._group_filter]

    def _matching_camera_indices(self) -> list[int]:
        # Search the full inventory, even when the wall shows one recorder.
        query = self._search_text.casefold().strip()
        result = []
        for i, entry in enumerate(self._entries):
            alias = (
                self._display_names.camera_name(
                    entry.nvr_group, entry.nvr_channel, entry.name
                )
                if entry.nvr_channel is not None else entry.name
            )
            if (not query or query in entry.name.casefold()
                    or query in alias.casefold()
                    or query in entry.location.casefold()
                    or query in entry.nvr_group.casefold()):
                result.append(i)
        return result

    def rename_inventory_item(self, host: str, camera_index: int) -> None:
        """Compatibility entry point: open the tree's in-place editor."""
        self.tree.begin_inline_rename(host, camera_index)

    def save_inline_camera_name(
        self, host: str, camera_index: int, text: str
    ) -> None:
        """Persist camera alias, then update only its labels, never streams."""
        if type(camera_index) is not int or not 0 <= camera_index < len(self._entries):
            return
        entry = self._entries[camera_index]
        if entry.nvr_group != host or entry.nvr_channel is None:
            return
        try:
            changed = self._display_names.__class__(
                dict(self._display_names.cameras)
            )
            changed.set_camera(
                host, entry.nvr_channel, clean_alias(text), entry.name
            )
            save_names(changed)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Name not saved", str(exc))
            return
        self._display_names = changed
        label = changed.camera_name(host, entry.nvr_channel, entry.name)
        # Preserve camera-tree scroll position and current selection.
        self.tree.update_camera_name(
            host, camera_index, label, entry.nvr_channel
        )
        for slot, tile in self._visible_tiles.items():
            camera = self._camera_for_slot(slot)
            if camera != camera_index:
                continue
            tile.update_display_name(label)
        if self._inline_editor is not None:
            editor = self._inline_editor
            editor.names = changed
            editor.render()
        self.info_label.setText("Camera name saved locally · NVR unchanged")
        if self._search_text.strip():
            # Wait until the inline editor has closed before hiding its row.
            self.search_timer.start()

    def _apply_browser_selection(self, *, resume: bool = True) -> None:
        # Choosing a source in the browser returns to the regular inventory.
        if self._custom_view_id is not None:
            self._custom_view_id = None
            self.layout_combo.setEnabled(True)
            self.layout_combo.blockSignals(True)
            self.layout_combo.setCurrentIndex(max(0, self.layout_combo.findData(self._all_grid)))
            self.layout_combo.blockSignals(False)
            self.per_page = self._all_grid or self._auto_page_size(len(self._entries))
            self._refresh_view_options()
        was_playing = self._playing_profiles
        self.stop_streams()
        indices = self._filter_visible_indices()
        self._slot_camera = dict(enumerate(indices))
        self.camera_count = len(indices)
        self._apply_auto_layout()
        self.page = 0
        self._single_slot = None
        self._focus_return_page = None
        self.back_button.hide()
        self.render_page()
        self._sync_rotation()
        if was_playing and indices and resume:
            self.play_imported_page()
        else:
            self.info_label.clear()
        return was_playing

    def search_cameras(self, value: str) -> None:
        self._search_text = value
        self.search_timer.start()

    def _apply_sidebar_search(self) -> None:
        matching = set(self._matching_camera_indices())
        self.tree.filter_cameras(matching, bool(self._search_text.strip()))
        self.search_empty_label.setVisible(
            bool(self._search_text.strip()) and not matching
        )

    def _clear_sidebar_search(self) -> None:
        self.search_timer.stop()
        self._search_text = ""
        self.search_box.blockSignals(True)
        self.search_box.clear()
        self.search_box.blockSignals(False)
        self._apply_sidebar_search()

    def show_all_cameras(self) -> None:
        if not self._entries:
            return
        self._group_filter = None
        self._clear_sidebar_search()
        self._apply_browser_selection()

    def select_tree_item(self, item, column: int) -> None:
        if self._inline_editor is not None:
            return
        if not self._entries:
            return
        camera = item.data(0, Qt.ItemDataRole.UserRole)
        group = item.data(0, Qt.ItemDataRole.UserRole + 1)
        if not group:
            return
        self._jump_to_source(group, camera if isinstance(camera, int) else None)

    def _jump_to_source(self, host: str, camera: int | None = None) -> None:
        """Navigate the whole inventory, never filter the wall to one recorder."""
        candidates = [i for i, entry in enumerate(self._entries)
                      if entry.nvr_group == host]
        if not candidates:
            return
        target = candidates[0] if camera is None else camera
        if target not in candidates:
            return
        # Preserve the saved arrangement when it contains the complete inventory.
        # A legacy partial layout must not hide cameras during source navigation.
        complete = set(self._slot_camera.values()) == set(range(len(self._entries)))
        if not complete or self._group_filter is not None:
            self._group_filter = None
            was_playing = self._apply_browser_selection(resume=False)
        else:
            was_playing = self._playing_profiles
        slot = next((slot for slot, idx in self._slot_camera.items()
                     if idx == target), None)
        if slot is None:
            return
        page = slot // self.per_page
        if camera is None and self._single_slot is None and page == self.page and complete:
            return
        if camera is not None and self._single_slot == target and complete:
            return
        self.stop_streams()
        self.page = page
        self._single_slot = target if camera is not None else None
        self._focus_return_page = page if camera is not None else None
        self.back_button.setVisible(camera is not None)
        self.render_page()
        self._sync_rotation()
        if was_playing:
            self.play_imported_page()

    def toggle_single(self, slot: int) -> None:
        if slot not in self._visible_tiles or self._camera_for_slot(slot) is None:
            return
        if self._single_slot == slot:
            self.back_to_grid()
            return
        was_playing = self._playing_profiles
        demo_count = self._demo_count
        self.stop_streams()
        self._focus_return_page = self.page
        self._focus_return_demo_count = demo_count
        self._single_slot = (
            self._slot_camera[slot] if self._entries else slot
        )
        self.back_button.show()
        self._sync_rotation()
        self.render_page()
        if was_playing:
            self.play_imported_page()
        elif demo_count:
            self.play_demo(1)

    def back_to_grid(self) -> None:
        if self._single_slot is None:
            return
        was_playing = self._playing_profiles
        demo_count = self._focus_return_demo_count
        focused_camera = self._single_slot
        self.stop_streams()
        self._single_slot = None
        if self._focus_return_page is not None:
            self.page = self._focus_return_page
            if self._entries:
                # Return to the currently displayed camera's grid page when
                # it belongs to the original filter; otherwise restore the
                # original grid page without discarding that filter.
                match = next(
                    (grid_slot for grid_slot, entry_idx in self._slot_camera.items()
                     if entry_idx == focused_camera), None
                )
                if match is not None:
                    self.page = match // self.per_page
        self._focus_return_page = None
        self._focus_return_demo_count = 0
        self.back_button.hide()
        self.render_page()
        if was_playing:
            self.play_imported_page()
        elif demo_count:
            self.play_demo(demo_count)
        self._sync_rotation()

    def change_layout(self) -> None:
        # The operator can change grid without opening an advanced Layouts UI.
        # Retile the locally saved single wall while retaining camera ordering.
        selected_size = self.layout_combo.currentData()
        if self._custom_view_id is None:
            self._all_grid = selected_size
        if self._custom_view_id is not None:
            current = self._layouts.get(self._custom_view_id)
            if current is not None and current.name != "My Wall":
                self.layout_combo.blockSignals(True)
                self.layout_combo.setCurrentIndex(self.layout_combo.findData(current.size))
                self.layout_combo.blockSignals(False)
                self.info_label.setText("Change preset grid in Presets editor.")
                return
            if current is not None and current.name == "My Wall":
                size = (self._auto_page_size(
                            sum(key is not None for key in current.flatten())
                        ) if selected_size is None else int(selected_size))
                if size != current.size:
                    updated = self._layouts.clone()
                    wall = updated.get(current.id)
                    keys = wall.flatten()
                    # Padding at the end of a previous grid is not a camera;
                    # discard it before retiling to avoid empty trailing pages.
                    while keys and keys[-1] is None:
                        keys.pop()
                    page_count_needed = max(1, (len(keys) + size - 1) // size)
                    if page_count_needed > MAX_PAGES:
                        self.info_label.setText(
                            "Too many camera pages for this grid size"
                        )
                        self.layout_combo.blockSignals(True)
                        previous = self.layout_combo.findData(current.size)
                        if previous >= 0:
                            self.layout_combo.setCurrentIndex(previous)
                        self.layout_combo.blockSignals(False)
                        return
                    wall.size = size
                    wall.pages = [
                        keys[i:i + size] + [None] * (size - len(keys[i:i + size]))
                        for i in range(0, len(keys), size)
                    ] or [[None] * size]
                    try:
                        save_layouts(updated)
                    except (OSError, ValueError) as exc:
                        self.info_label.setText(f"Grid change not saved: {exc}")
                        self.layout_combo.blockSignals(True)
                        previous = self.layout_combo.findData(current.size)
                        if previous >= 0:
                            self.layout_combo.setCurrentIndex(previous)
                        self.layout_combo.blockSignals(False)
                        return
                    self._layouts = updated
                    self.per_page = size
        # Save the chosen layout after a deliberate UI change. A failed disk
        # write must not interrupt playback or prevent layout changes.
        try:
            save_grid_preference(self.layout_combo.currentData())
        except OSError:
            pass
        was_playing = self._playing_profiles
        self.stop_streams()
        requested = self.layout_combo.currentData()
        self.per_page = (
            self._auto_page_size(self.camera_count)
            if requested is None else int(requested)
        )
        if self._custom_view_id is not None:
            view = self._layouts.get(self._custom_view_id)
            if view is not None and view.name == "My Wall":
                self.camera_count = view.size * len(view.pages)
                self.per_page = view.size
        self.page = 0
        self._single_slot = None
        self._focus_return_page = None
        self.back_button.hide()
        self.render_page()
        self._sync_rotation()
        if was_playing:
            self.play_imported_page()

    def change_count(self, count: int) -> None:
        if self._entries:
            return
        self.stop_streams()
        self.camera_count = count
        self._apply_auto_layout()
        self.page = min(self.page, self._total_pages()-1)
        self.render_page()
        self._sync_rotation()

    def navigate(self, direction: int) -> None:
        """Arrow buttons/keys navigate pages in grid and cameras in focus."""
        if direction not in (-1, 1):
            raise ValueError("Direction must be -1 or 1")
        if self._single_slot is not None:
            self._step_focused_camera(direction)
        else:
            self.change_page(self.page + direction)

    def _step_focused_camera(self, direction: int) -> None:
        if self._single_slot is None or self._focus_camera_count() <= 1:
            return
        was_playing = self._playing_profiles
        demo_count = self._demo_count
        if self._custom_view_id is not None:
            ordered = self._custom_order()
            position = ordered.index(self._single_slot) if self._single_slot in ordered else 0
            next_slot = ordered[(position + direction) % len(ordered)]
        else:
            next_slot = (self._single_slot + direction) % self._focus_camera_count()
        self.stop_streams()
        self._single_slot = next_slot
        # Grid's filtered selection and page are retained until Back to grid.
        self.render_page()
        if was_playing:
            self.play_imported_page()
        elif demo_count:
            self.play_demo(1)
        # Restart the clock after an operator changes cameras. It also ensures
        # an automatic rotation gets a full interval after switching.
        if self.timer.isActive():
            self.timer.start()
        self._update_rotation_countdown()

    def change_page(self, page: int) -> None:
        if not 0 <= page < self._total_pages() or self._single_slot is not None:
            return
        if page != self.page:
            was_playing = self._playing_profiles
            self.stop_streams()
            self.page = page
            self.render_page()
            if was_playing:
                self.play_imported_page()
        if self.timer.isActive():
            self.timer.start()
        self._update_rotation_countdown()

    def _rotation_playlist(self):
        available = {camera_key(e.nvr_group, e.nvr_channel)
                     for e in self._entries if e.nvr_channel is not None}
        ids = [v.id for v in self._layouts.views if any(k in available for k in v.flatten())]
        views = playlist_views(self._layouts, self._custom_view_id, ids, bool(self._entries))
        counts = {v.id: len(v.pages) for v in self._layouts.views if v.id in ids}
        counts[None] = page_count(len(self._entries), self._all_grid or self._auto_page_size(len(self._entries))) if self._entries else 0
        if self._layouts.rotation_mode == "current":
            counts[self._custom_view_id] = self._total_pages()
        return views, counts

    def open_rotation_settings(self):
        dialog = PlaylistDialog(self._layouts, ROTATION_INTERVALS_MINUTES, self)
        self._editing_layout = True
        self._sync_rotation()
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            try:
                updated = dialog.updated_library()
                save_layouts(updated)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Not saved", str(exc))
                return
            self._layouts = updated
            self.rotate_interval_combo.blockSignals(True)
            self.rotate_interval_combo.setCurrentIndex(
                self.rotate_interval_combo.findData(updated.rotation_minutes))
            self.rotate_interval_combo.blockSignals(False)
            self.timer.setInterval(updated.rotation_minutes * 60 * 1000)
        finally:
            self._editing_layout = False
            self._sync_rotation()

    def next_rotated_page(self) -> None:
        if self._editing_layout:
            return
        if self._single_slot is not None:
            if self._layouts.rotation_mode == "current":
                self._step_focused_camera(1)
            return
        if self._layouts.rotation_mode == "current":
            self.change_page((self.page + 1) % self._total_pages())
            return
        views, counts = self._rotation_playlist()
        target = next_page(views, self._custom_view_id, self.page, counts,
                           loop=self._layouts.rotation_mode != "once")
        if target is None and self._layouts.rotation_mode == "once":
            self.rotate_button.setChecked(False)
        if target is None:
            return
        view_id, page = target
        if view_id != self._custom_view_id:
            if view_id is None:
                self._choose_view(0)
                self._refresh_view_options()
            else:
                self._set_custom_view(view_id)
        if self.page != page:
            self.change_page(page)
        if self.timer.isActive():
            self.timer.start()
        self._update_rotation_countdown()

    def _rotation_possible(self) -> bool:
        if self._editing_layout:
            return False
        if self._single_slot is not None:
            return self._layouts.rotation_mode == "current" and self._focus_camera_count() > 1
        if self._layouts.rotation_mode == "current":
            return self._total_pages() > 1
        views, counts = self._rotation_playlist()
        if self._layouts.rotation_mode == "once":
            return any(counts.get(v, 0) for v in views)
        return sum(counts.get(v, 0) for v in views) > 1 or any(counts.get(v, 0) and v != self._custom_view_id for v in views)

    def _update_rotation_countdown(self) -> None:
        """Show the real timer while rotation is possible in either viewing mode."""
        counting = (
            self.rotate_button.isChecked()
            and self._rotation_possible()
            and self.timer.isActive()
        )
        self.rotate_countdown_group.setVisible(counting)
        if not counting:
            self.countdown_timer.stop()
            return
        remaining = max(0, min(self.timer.remainingTime(), self.timer.interval()))
        seconds = (remaining + 999) // 1000
        minutes, seconds = divmod(seconds, 60)
        self.rotate_countdown.setText(f"{minutes:02d}:{seconds:02d}")

    def _sync_rotation(self) -> None:
        if self.rotate_button.isChecked() and self._rotation_possible():
            # Preserve remaining time when entering/leaving focus.
            if not self.timer.isActive():
                self.timer.start()
            if not self.countdown_timer.isActive():
                self.countdown_timer.start()
        else:
            self.timer.stop()
            self.countdown_timer.stop()
        self._update_rotation_countdown()

    def toggle_rotation(self, enabled: bool) -> None:
        self.rotate_status.setText("On" if enabled else "Off")
        self.rotate_status.setStyleSheet(
            "color: #83D7C0; font-weight: 700;" if enabled else "color: #98AABA;"
        )
        # The interval is configurable only when page rotation is enabled.
        # Preserve the selected minutes when rotation is switched off.
        self.rotate_interval_combo.setEnabled(enabled)
        self.rotate_interval_label.setEnabled(enabled)
        self._sync_rotation()

    def change_rotation_interval_choice(self, _index: int) -> None:
        """Apply one of the six supported page-rotation intervals."""
        minutes = int(self.rotate_interval_combo.currentData())
        updated = self._layouts.clone()
        updated.rotation_minutes = minutes
        try:
            save_layouts(updated)
        except (OSError, ValueError):
            self.info_label.setText("Rotation interval not saved.")
        else:
            self._layouts = updated
        self.timer.setInterval(minutes * 60 * 1000)
        if self.timer.isActive():
            self.timer.start()
        self._update_rotation_countdown()

    def _sync_fullscreen_button(self) -> None:
        fullscreen = self.isFullScreen()
        text = "Exit fullscreen" if fullscreen else "Fullscreen"
        self.fullscreen_button.setText(text)
        self.fullscreen_button.setAccessibleName(text)
        self.fullscreen_button.setToolTip(
            "Exit fullscreen (Esc)" if fullscreen else "Enter fullscreen")
        set_button_icon(self.fullscreen_button,
                        "exit-fullscreen" if fullscreen else "fullscreen")

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if (event.type() == QEvent.Type.WindowStateChange
                and hasattr(self, "fullscreen_button")):
            old_state = event.oldState()
            if self.isFullScreen() and not old_state & Qt.WindowState.WindowFullScreen:
                self._fullscreen_restore_maximized = bool(
                    old_state & Qt.WindowState.WindowMaximized)
            self._sync_fullscreen_button()

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            if self._fullscreen_restore_maximized:
                self.showMaximized()
            else:
                self.showNormal()
        else:
            self.showFullScreen()

    def keyPressEvent(self, event) -> None:
        if self._inline_editor is not None:
            if event.key() == Qt.Key.Key_Escape:
                self._cancel_inline_preset()
                event.accept()
            else:
                super().keyPressEvent(event)
            return
        if event.key() == Qt.Key.Key_Escape and self._single_slot is not None:
            self.back_to_grid()
        elif event.key() == Qt.Key.Key_Right:
            self.navigate(1)
        elif event.key() == Qt.Key.Key_Left:
            self.navigate(-1)
        elif event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.toggle_fullscreen()
        else:
            super().keyPressEvent(event)

    def _nvr_for(self, entry: CameraEntry) -> Source | None:
        # XLSX-only mode: camera address, username and password are ignored.
        config = self._nvr_logins.get(entry.nvr_group)
        # Never start a network session merely because a non-secret device
        # profile was restored. The operator must enter a login this session.
        return (
            nvr_source(
                entry, config,
                main_stream=quality_for_layout(
                    self.per_page, self._single_slot is not None
                ).main_stream,
            )
            if config and config.protocol and config.username else None
        )

    def _change_startup_autoconnect(self, enabled: bool) -> None:
        self._auto_connect_enabled = enabled
        try:
            save_auto_connect_preference(enabled)
        except OSError:
            self.info_label.setText("Could not save launch preference.")
        if not enabled:
            self._cancel_auto_start()
        elif not self._trusted_startup_hosts:
            self.info_label.setText(
                "Start on launch enabled · First connect and verify live video"
            )

    def _cancel_auto_start(self) -> None:
        queued_slots = {item.slot for _, item in self._auto_probe_queue + self._auto_ready}
        for items in self._auto_queued.values():
            queued_slots.update(item.slot for item in items)
        for slot in queued_slots:
            tile = self._visible_tiles.get(slot)
            if tile is not None and slot not in self._active:
                tile.show_status("NOT CONNECTED")
        self._auto_session = False
        self._auto_launch_timer.stop()
        self._auto_probe_queue.clear()
        self._auto_queued.clear()
        self._auto_ready.clear()
        self._auto_inflight.clear()
        self._auto_wait_host = None
        self._auto_wait_slot = None
        self._auto_probe_alternates.clear()
        self._auto_probe_current.clear()
        self._auto_probe_attempts.clear()
        self._auto_probe_due.clear()
        self._auto_channel_attempts.clear()
        self._auto_channel_due.clear()

    def _start_verified_cameras_on_launch(self) -> None:
        if (self._closing or not self._auto_connect_enabled
                or not self._entries or os.environ.get("CAMWALL_DEV_MODE") == "1"):
            return
        prepared: dict[str, list[Assignment]] = {}
        for slot in self._visible_slots()[:MAX_ACTIVE]:
            idx = self._camera_for_slot(slot)
            if idx is None:
                continue
            entry = self._entries[idx]
            host = entry.nvr_group
            # Credentials have to be saved in the OS vault and the NVR must
            # have produced a decoded frame in a prior manual session.
            profile = next((n for n in self._saved_nvrs if n.host == host), None)
            config = self._nvr_logins.get(host)
            if (profile is None or not profile.remember_password
                    or host in self._auth_blocked_hosts
                    or host not in self._trusted_startup_hosts
                    or config is None or not config.username or not config.password):
                continue
            source = self._nvr_for(entry)
            if source is not None:
                prepared.setdefault(host, []).append(Assignment(slot, source, None))
        if not prepared:
            if self._auto_connect_enabled:
                self.info_label.setText(
                    "Start on launch is on · Verify live view and save recorder passwords first"
                )
            return
        # One first-frame gate per host. Never start all 16 unauthenticated
        # channels on launch, especially if the recorder is locking accounts.
        self._auto_probe_queue = []
        self._auto_queued = {}
        for host, items in prepared.items():
            # The first profile channel is not necessarily connected to a
            # camera. Probe the most recently confirmed, actually decoded
            # channel first instead of blindly using CH 01.
            confirmed = self._verified_channels.get(host, [])
            candidates: list[Assignment] = []
            for number in reversed(confirmed):
                candidate = next(
                    (item for item in items
                     if (idx := self._camera_for_slot(item.slot)) is not None
                     and self._entries[idx].nvr_channel == number),
                    None,
                )
                if candidate is not None and all(
                    item.slot != candidate.slot for item in candidates
                ):
                    candidates.append(candidate)
            if not candidates:
                # Old host-level verification carries no channel-level
                # evidence. Never guess which camera should authenticate.
                self.info_label.setText(
                    "Start on launch needs a verified camera channel · "
                    "Connect manually once to confirm a working channel"
                )
                continue
            # Prefer another previously working channel, then allow only a
            # bounded retry of a known working channel for transient failures.
            attempts = candidates[:AUTO_PROBE_MAX_ATTEMPTS]
            while len(attempts) < AUTO_PROBE_MAX_ATTEMPTS:
                attempts.append(candidates[0])
            self._auto_probe_queue.append((host, attempts[0]))
            self._auto_probe_alternates[host] = attempts[1:]
            self._auto_probe_attempts[host] = 0
            self._auto_queued[host] = [
                item for item in items if item.slot != attempts[0].slot
            ]
        self._auto_ready.clear()
        self._auto_inflight.clear()
        self._auto_wait_host = None
        self._auto_wait_slot = None
        if not self._auto_probe_queue:
            return
        self._auto_session = True
        self._playing_profiles = True
        now = time.monotonic()
        self._queued_at = {item.slot: now for _, item in self._auto_probe_queue}
        self._queued_at.update({item.slot: now for items in self._auto_queued.values() for item in items})
        for _, item in self._auto_probe_queue:
            tile = self._visible_tiles.get(item.slot)
            if tile is not None:
                tile.show_status("QUEUED · WAITING FOR CONNECTION")
        for items in self._auto_queued.values():
            for item in items:
                tile = self._visible_tiles.get(item.slot)
                if tile is not None:
                    tile.show_status("QUEUED · WAITING FOR RECORDER")
        self.info_label.setText("Restoring verified camera sessions…")
        self._advance_auto_start()

    def _advance_auto_start(self) -> None:
        if not self._auto_session or self._closing:
            self._auto_launch_timer.stop()
            return
        if self._auto_wait_host is not None or self._retiring:
            # Never expand a recorder until it delivers its first real frame,
            # and never start a new recorder while old workers are retiring.
            return
        now = time.monotonic()
        # Probe another NVR while one is cooling down after a transient
        # failure, without launching more than one stream per timer tick.
        ready_index = next(
            (i for i, (host, _) in enumerate(self._auto_probe_queue)
             if host not in self._auth_blocked_hosts
             and self._host_cooldowns.get(host, 0.0) <= now
             and self._auto_probe_due.get(host, 0.0) <= now
             and sum(h == host for h in self._starting_hosts.values())
                 < MAX_PARALLEL_CONNECTS_PER_NVR),
            None,
        )
        if (ready_index is not None and len(self._active) < MAX_ACTIVE
                and len(self._starting_hosts) < MAX_PARALLEL_CONNECTS):
            host, assignment = self._auto_probe_queue[ready_index]
            self._auto_probe_queue.pop(ready_index)
            self._auto_probe_due.pop(host, None)
            self._auto_wait_host = host
            self._auto_wait_slot = assignment.slot
            self._auto_probe_current[host] = assignment
            self._auto_inflight[assignment.slot] = host
            self._starting_hosts[assignment.slot] = host
            self._launch(assignment.slot, assignment.direct, "NVR")
        else:
            # Secondary cameras (including bounded retries) are also paced.
            ready_index = next(
                (i for i, (host, item) in enumerate(self._auto_ready)
                 if host not in self._auth_blocked_hosts
                 and self._host_cooldowns.get(host, 0.0) <= now
                 and self._auto_channel_due.get(item.slot, 0.0) <= now
                 and sum(h == host for h in self._starting_hosts.values())
                     < MAX_PARALLEL_CONNECTS_PER_NVR),
                None,
            )
            if (ready_index is not None and len(self._active) < MAX_ACTIVE
                    and len(self._starting_hosts) < MAX_PARALLEL_CONNECTS):
                host, assignment = self._auto_ready[ready_index]
                self._auto_ready.pop(ready_index)
                self._auto_channel_due.pop(assignment.slot, None)
                self._auto_inflight[assignment.slot] = host
                self._starting_hosts[assignment.slot] = host
                self._launch(assignment.slot, assignment.direct, "NVR")
            elif (not self._auto_probe_queue and not self._auto_ready
                  and not self._auto_inflight):
                # Keep safety monitoring armed until every startup worker
                # either produced video or exhausted bounded retries.
                self._auto_session = False
                self._auto_launch_timer.stop()
                return
        if not self._auto_launch_timer.isActive():
            self._auto_launch_timer.start()

    def _auto_failed_probe(self, slot: int, reason: str) -> None:
        """Recover a transient first-frame failure without flooding the NVR."""
        if not self._auto_session or slot != self._auto_wait_slot:
            return
        host = self._auto_wait_host
        if host is None:
            return
        failed = self._auto_probe_current.get(host)
        self._auto_wait_host = None
        self._auto_wait_slot = None
        self._auto_inflight.pop(slot, None)
        self._release_connect_slot(slot)
        self._retry_targets.pop(slot, None)
        self._retry_due.pop(slot, None)
        alternatives = self._auto_probe_alternates.get(host, [])
        if not alternatives:
            self._auto_failed_host(
                host, f"{reason} · STARTUP RETRIES EXHAUSTED"
            )
            return
        next_probe = alternatives.pop(0)
        attempt = self._auto_probe_attempts.get(host, 0)
        delay = AUTO_PROBE_RETRY_DELAYS_S[
            min(attempt, len(AUTO_PROBE_RETRY_DELAYS_S) - 1)
        ]
        if reason in ("MONITOR REJECTED", "NVR MONITOR REJECTED",
                      "NVR CLAIM FAILED", "NVR MONITOR START FAILED"):
            delay = max(delay, CAPACITY_BACKOFF_S)
            self._host_cooldowns[host] = time.monotonic() + delay
        self._auto_probe_attempts[host] = attempt + 1
        self._auto_probe_due[host] = time.monotonic() + delay
        self._auto_probe_queue.append((host, next_probe))
        # The previous probe still belongs to the camera wall. Try it after
        # one of its known working siblings confirms this NVR is reachable.
        waiting = self._auto_queued.get(host, [])
        if failed is not None and failed.slot != next_probe.slot and all(
            item.slot != failed.slot for item in waiting
        ):
            waiting.append(failed)
        self._auto_queued[host] = [
            item for item in waiting if item.slot != next_probe.slot
        ]
        if next_probe.slot != slot:
            old_tile = self._visible_tiles.get(slot)
            if old_tile is not None:
                old_tile.show_status("QUEUED · WAITING FOR RECORDER")
        tile = self._visible_tiles.get(next_probe.slot)
        if tile is not None:
            tile.show_status(
                f"{reason} · STARTUP RETRY {attempt + 2}/"
                f"{AUTO_PROBE_MAX_ATTEMPTS} IN {delay:g}s"
            )
        self.info_label.setText("Reconnecting…")
        self.info_label.setToolTip(
            f"Recorder {host}: {reason} · next attempt in {delay:g}s"
        )
        self._advance_auto_start()

    def _auto_first_frame(self, slot: int) -> None:
        if not self._auto_session:
            return
        self._auto_inflight.pop(slot, None)
        self._release_connect_slot(slot)
        self._auto_channel_due.pop(slot, None)
        self._auto_channel_attempts.pop(slot, None)
        if slot == self._auto_wait_slot:
            host = self._auto_wait_host
            self._auto_wait_host = None
            self._auto_wait_slot = None
            if host is not None:
                self._auto_probe_alternates.pop(host, None)
                self._auto_probe_current.pop(host, None)
                self._auto_probe_attempts.pop(host, None)
                self._auto_probe_due.pop(host, None)
                self._auto_ready.extend(
                    (host, item) for item in self._auto_queued.pop(host, [])
                )
                # Probe the next recorder before expanding all channels.
                self._advance_auto_start()
        elif (not self._auto_probe_queue and not self._auto_ready
              and not self._auto_inflight and self._auto_wait_host is None):
            self._auto_session = False
            self._auto_launch_timer.stop()
            self._update_info()

    def _auto_failed_host(self, host: str, reason: str) -> None:
        if not self._auto_session:
            return
        queued_slots = {item.slot for h, item in self._auto_probe_queue + self._auto_ready
                        if h == host}
        queued_slots.update(item.slot for item in self._auto_queued.get(host, []))
        failed_probe = self._auto_probe_current.get(host)
        if failed_probe is not None:
            queued_slots.add(failed_probe.slot)
        for slot in queued_slots:
            tile = self._visible_tiles.get(slot)
            if tile is not None and not tile._live:
                tile.show_status(reason)
        self._auto_probe_queue = [
            pair for pair in self._auto_probe_queue if pair[0] != host
        ]
        self._auto_ready = [
            pair for pair in self._auto_ready if pair[0] != host
        ]
        self._auto_queued.pop(host, None)
        self._auto_probe_alternates.pop(host, None)
        self._auto_probe_current.pop(host, None)
        self._auto_probe_attempts.pop(host, None)
        self._auto_probe_due.pop(host, None)
        if self._auto_wait_host == host:
            self._auto_wait_host = None
            self._auto_wait_slot = None
        for slot, current_host in list(self._auto_inflight.items()):
            if current_host != host:
                continue
            self._auto_inflight.pop(slot, None)
            self._release_connect_slot(slot)
            self._retry_targets.pop(slot, None)
            self._retry_due.pop(slot, None)
            self._auto_channel_due.pop(slot, None)
            self._auto_channel_attempts.pop(slot, None)
            worker = self._active.pop(slot, None)
            if worker is not None:
                worker.request_stop()
                self._retiring.add(worker)
            tile = self._visible_tiles.get(slot)
            if tile is not None:
                tile.show_status(reason)
        self.info_label.setText(
            "Recorder unavailable"
        )
        self.info_label.setToolTip(f"Recorder {host}: {reason}")
        self._advance_auto_start()

    def _auto_failed_channel(self, slot: int, reason: str) -> None:
        """Retry a non-auth secondary failure without stopping siblings."""
        if not self._auto_session or slot not in self._auto_inflight:
            return
        host = self._auto_inflight.pop(slot)
        self._release_connect_slot(slot)
        target = self._retry_targets.pop(slot, None)
        self._retry_due.pop(slot, None)
        attempt = self._auto_channel_attempts.get(slot, 0)
        tile = self._visible_tiles.get(slot)
        if (target is not None and attempt < len(AUTO_CHANNEL_RETRY_DELAYS_S)):
            delay = AUTO_CHANNEL_RETRY_DELAYS_S[attempt]
            if reason in ("MONITOR REJECTED", "NVR MONITOR REJECTED",
                          "NVR CLAIM FAILED", "NVR MONITOR START FAILED"):
                delay = max(delay, CAPACITY_BACKOFF_S)
                self._host_cooldowns[host] = time.monotonic() + delay
            self._auto_channel_attempts[slot] = attempt + 1
            self._auto_channel_due[slot] = time.monotonic() + delay
            self._auto_ready.append(
                (host, Assignment(slot, target[0], None))
            )
            if tile is not None:
                tile.show_status(
                    f"{reason} · RETRY {attempt + 1}/"
                    f"{len(AUTO_CHANNEL_RETRY_DELAYS_S)} IN {delay:g}s"
                )
        else:
            self._auto_channel_due.pop(slot, None)
            self._auto_channel_attempts.pop(slot, None)
            if tile is not None:
                tile.show_status(f"{reason} · CHANNEL UNAVAILABLE")
        self._advance_auto_start()

    def _manual_connect(self) -> None:
        # Only explicit operator action permits another authentication attempt.
        self._auth_blocked_hosts.clear()
        self._host_cooldowns.clear()
        self.play_imported_page()

    def play_imported_page(self) -> None:
        if self._auto_session:
            self._cancel_auto_start()
        self._demo_count = 0
        if not self._entries:
            self.info_label.setText("Click + Add NVR first.")
            return
        assignments = []
        missing_login: list[int] = []
        missing_mapping: list[int] = []
        for slot in self._visible_slots()[:MAX_ACTIVE]:
            camera = self._camera_for_slot(slot)
            if camera is None:
                continue
            entry = self._entries[camera]
            if entry.nvr_channel is None or entry.nvr_group == "Ungrouped":
                missing_mapping.append(slot)
                continue
            source = self._nvr_for(entry)
            if source is None:
                missing_login.append(slot)
                continue
            assignments.append(Assignment(slot, source, None))
        self._playing_profiles = True
        self._schedule(assignments)
        for slot in missing_mapping:
            self._visible_tiles[slot].show_status("NVR MAPPING MISSING")
        for slot in missing_login:
            self._visible_tiles[slot].show_status("SET NVR LOGIN FIRST")
        if not assignments:
            self.info_label.setText(
                f"No NVRs started · {len(missing_login)} need login, "
                f"{len(missing_mapping)} need channel mapping"
            )

    def play_demo(self, count: int) -> None:
        if self._auto_session:
            self._cancel_auto_start()
        self._demo_count = count
        slots = self._visible_slots()[:count]
        self._playing_profiles = False
        self._schedule([Assignment(slot, Source("demo", ""), None) for slot in slots])

    def _schedule(self, assignments: list[Assignment]) -> None:
        self.stop_streams(keep_mode=True)
        self._pending = assignments[:MAX_ACTIVE]
        now = time.monotonic()
        self._queued_at = {item.slot: now for item in self._pending}
        for item in self._pending:
            tile = self._visible_tiles.get(item.slot)
            if tile is not None:
                tile.show_status("QUEUED · WAITING FOR CONNECTION")
        self.info_label.setText("Stopping old streams..." if self._retiring else "Connecting...")
        self._start_pending()

    def _source_host(self, source: Source | None, slot: int) -> str:
        camera = self._camera_for_slot(slot)
        if camera is not None and camera < len(self._entries):
            group = self._entries[camera].nvr_group
            if group and group != "Ungrouped":
                return group
        if source is not None:
            if source.protocol == "dvrip":
                return source.address
            if source.protocol == "rtsp":
                # Parse URLs locally; never show the credential-bearing URL.
                try:
                    return urlsplit(source.address).hostname or "unknown-host"
                except ValueError:
                    return "unknown-host"
        return "demo"

    def _release_connect_slot(self, slot: int) -> None:
        self._starting_hosts.pop(slot, None)

    def _host_has_fresh_video(self, host: str, now: float) -> bool:
        return any(
            slot not in self._timing_out
            and self._source_host(self._retry_targets.get(slot, (None, ""))[0], slot) == host
            and (age := self._frame_telemetry.health(slot, now).age_s) is not None
            and age < FRAME_STALE_SECONDS
            for slot in self._active
        )

    def _connection_eligible(self, host: str, now: float) -> bool:
        if (host in self._auth_blocked_hosts
                or self._host_cooldowns.get(host, 0.0) > now
                or len(self._starting_hosts) >= MAX_PARALLEL_CONNECTS
                or sum(h == host for h in self._starting_hosts.values()) >= MAX_PARALLEL_CONNECTS_PER_NVR):
            return False
        interval = CONNECTION_LAUNCH_INTERVAL_MS / 1000
        if now < self._host_last_launch.get(host, -1e9) + interval:
            return False
        if now >= self._connection_due:
            return True
        # Only accelerate between different recorders with fresh, real video.
        # Cold starts and reconnects to the same recorder retain normal pacing.
        previous = self._last_launch_host
        return (
            previous is not None and previous != host
            and now >= self._connection_due - interval + CROSS_HOST_INTERVAL_MS / 1000
            and self._host_has_fresh_video(previous, now)
            and self._host_has_fresh_video(host, now)
        )

    def _reserve_connection(self, slot: int, host: str, now: float) -> None:
        self._starting_hosts[slot] = host
        self._host_last_launch[host] = now
        self._last_launch_host = host
        self._connection_due = now + CONNECTION_LAUNCH_INTERVAL_MS / 1000

    def _start_pending(self) -> None:
        """Prefer idle recorders and pace starts against shared safety limits."""
        if self._closing or self._retiring or self._pending is None:
            return
        now = time.monotonic()
        eligible = []
        retained = []
        for item in self._pending:
            if item.slot not in self._visible_tiles or item.slot in self._active:
                continue
            source = item.direct
            if source is None:
                self._visible_tiles[item.slot].show_status("NO NVR SOURCE")
                continue
            host = self._source_host(source, item.slot)
            if source.protocol != "demo" and host in self._auth_blocked_hosts:
                self._visible_tiles[item.slot].show_status("AUTHENTICATION REJECTED · CHECK NVR ACCOUNT")
                continue
            retained.append(item)
            if source.protocol == "demo" or self._connection_eligible(host, now):
                # Spread starts across recorders before filling a second slot.
                eligible.append((sum(h == host for h in self._starting_hosts.values()),
                                 self._host_last_launch.get(host, -1e9),
                                 len(retained) - 1, host))
        self._pending = retained
        if eligible and len(self._active) < MAX_ACTIVE:
            _, _, idx, host = min(eligible)
            item = self._pending.pop(idx)
            source = item.direct
            if source.protocol != "demo":
                self._reserve_connection(item.slot, host, now)
            self._launch(item.slot, source, "DEMO" if source.protocol == "demo" else "NVR")
            if source.protocol == "demo":
                QTimer.singleShot(0, self._start_pending)
        if self._pending:
            if not self._connect_timer.isActive():
                self._connect_timer.start()
        else:
            self._pending = None
            self._connect_timer.stop()
        self._update_info()

    def _launch(self, slot: int, source: Source | None, phase: str) -> None:
        if slot not in self._visible_tiles or self._closing:
            return
        quality = quality_for_layout(
            self.per_page, self._single_slot is not None
        )
        if source and source.protocol == "dvrip":
            worker: Worker = DVRIPVideoWorker(
                slot, source.address, source.username, source.password,
                channel=source.channel,
                width=quality.width, height=quality.height, fps=quality.fps,
                main_stream=quality.main_stream,
                decoder_threads=decoder_thread_budget(self.per_page, self._single_slot is not None),
            )
        else:
            kwargs = dict(
                width=quality.width, height=quality.height, fps=quality.fps,
                decoder_threads=decoder_thread_budget(self.per_page, self._single_slot is not None),
            )
            worker = VideoWorker(
                slot, source.address if source and source.protocol != "demo" else None,
                **kwargs,
            )
        if hasattr(self, '_soak'):
            idx = self._camera_for_slot(slot)
            if idx is not None and 0 <= idx < len(self._entries):
                entry = self._entries[idx]
                self._soak.start(slot, entry.nvr_group, entry.nvr_channel)
        self._retry_targets[slot] = (source, phase)
        self._retry_due.pop(slot, None)
        self._last_status.pop(slot, None)
        self._frame_telemetry.forget(slot)
        self._first_frame_ms.pop(slot, None)
        self._active[slot] = worker
        self._phases[slot] = phase
        self._started[slot] = time.monotonic()
        queued = self._queued_at.pop(slot, self._started[slot])
        self._queue_ms[slot] = round(1000 * max(0, self._started[slot] - queued))
        self._visible_tiles[slot].show_status(f"{phase} CONNECTING")
        worker.status_changed.connect(
            lambda idx, status, w=worker: self._status_arrived(w, idx, status)
        )
        worker.finished.connect(lambda w=worker: self._worker_finished(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _status_arrived(self, worker: Worker, slot: int, status: str) -> None:
        # Signals emitted before a tile move can carry the old slot.
        # Trust identity, not the queued signal's original position.
        if self._active.get(slot) is not worker:
            slot = worker.camera_index
        if self._active.get(slot) is not worker or slot not in self._visible_tiles:
            return
        if status == "STOPPED":
            return
        self._last_status[slot] = status
        if hasattr(self, "_soak"):
            self._soak.emit("worker_status", slot, state=status if status.isupper() and len(status) < 80 and all(c.isalpha() or c in " _-" for c in status) else "OTHER")
        if status in AUTH_FAILURES:
            source, _ = self._retry_targets.get(slot, (None, ""))
            host = self._source_host(source, slot)
            self._auth_blocked_hosts.add(host)
            # Stop other handshakes, but preserve already-working streams.
            for other, other_host in list(self._starting_hosts.items()):
                if other != slot and other_host == host:
                    self._retry_targets.pop(other, None)
                    self._retry_due.pop(other, None)
                    self._last_status[other] = status
                    sibling = self._active.get(other)
                    if sibling is not None:
                        sibling.request_stop()
        if (self._auto_session and status in AUTH_FAILURES
                and slot in self._auto_inflight):
            self._auto_failed_host(
                self._auto_inflight[slot],
                "AUTHENTICATION REJECTED · STARTUP STOPPED",
            )
            return
        if status == "LIVE":
            return
        self._visible_tiles[slot].show_status(
            f"{self._phases.get(slot, 'STREAM')}: {status}"
        )

    def _drain_frames(self) -> None:
        now = time.monotonic()
        if now - self._loading_animation_at >= .03:
            self._loading_animation_at = now
            for tile in self._visible_tiles.values():
                if tile.label.loading:
                    tile.label.advance_loading()
        for slot, worker in list(self._active.items()):
            image = worker.take_latest_frame()
            if (image is not None and not image.isNull() and slot in self._visible_tiles
                    and slot not in self._timing_out):
                self._visible_tiles[slot].show_frame(image)
                self._frame_telemetry.received(slot)
                if slot not in self._first_frame_ms:
                    self._first_frame_ms[slot] = round(1000 * max(0, now - self._started.get(slot, now)))
                if (self._retry_attempts.get(slot, 0)
                        and now - self._started.get(slot, now) >= 60
                        and self._frame_telemetry.health(slot, now).fps >= 1):
                    self._retry_attempts.pop(slot, None)

                idx = self._camera_for_slot(slot)
                if idx is not None and self._entries:
                    entry = self._entries[idx]
                    host = entry.nvr_group
                    channel = entry.nvr_channel
                    if (self._playing_profiles and self._phases.get(slot) == "NVR"
                            and channel is not None
                            and (host, channel) not in self._session_live_channels):
                        self._session_live_channels.add((host, channel))
                        if not self._auto_session:
                            self._session_live_hosts.add(host)
                            self._trusted_startup_hosts.add(host)
                            self._verification_dirty = True
                        previously_working = self._verified_channels.get(host, [])
                        self._verified_channels[host] = (
                            [number for number in previously_working
                             if number != channel] + [channel]
                        )[-32:]
                        self._verification_dirty = True
                self._release_connect_slot(slot)
                self._auto_first_frame(slot)
        if self._pending is not None:
            self._start_pending()

    def _sample_system_resources(self, now: float) -> str:
        """Local main/decoder process usage, without network or disk writes."""
        if now - self._resource_sample_at < 2.0:
            return self._resource_summary
        self._resource_sample_at = now
        try:
            import psutil
            root = psutil.Process()
            processes = [root] + root.children(recursive=True)
            current = {proc.pid: self._resource_processes.get(proc.pid, proc)
                       for proc in processes}
            cpu = sum(proc.cpu_percent(interval=None) for proc in current.values())
            memory = sum(proc.memory_info().rss for proc in current.values())
            self._resource_processes = current
            cores = psutil.cpu_count(logical=True) or 1
            self._resource_summary = (
                f"CamWall + decoder CPU: {cpu / cores:.1f}% of system "
                f"({cpu / 100:.2f}/{cores} logical CPU equivalents) · RAM: {memory / (1024**2):.0f} MiB"
            )
        except (ImportError, OSError, RuntimeError):
            self._resource_summary = "CPU/RAM: unavailable (psutil optional)"
        except Exception:
            self._resource_summary = "CPU/RAM: unavailable"
        return self._resource_summary

    def _flush_verification(self) -> None:
        if not self._verification_dirty:
            return
        try:
            save_verified_hosts(self._trusted_startup_hosts)
            save_verified_channels(self._verified_channels)
            self._verification_dirty = False
        except OSError:
            pass

    def _update_frame_diagnostics(self) -> None:
        """Update one lightweight, no-video telemetry view per second."""
        now = time.monotonic()
        self._flush_verification()
        lines = ["LIVE STREAM DIAGNOSTICS  ·  local read-only measurements",
                 self._sample_system_resources(now)]
        fps_values = []
        stale = 0
        for slot, tile in sorted(self._visible_tiles.items()):
            camera = self._camera_for_slot(slot)
            if camera is None or not 0 <= camera < len(self._entries):
                continue
            entry = self._entries[camera]
            health = self._frame_telemetry.health(slot, now)
            if (slot in self._active and health.age_s is not None
                    and health.age_s >= FRAME_STALE_SECONDS):
                stale += 1
                tile.mark_stale()
            tile.set_display_fps(health.fps if slot in self._active
                                 and health.age_s is not None else None)
            if slot in self._active and health.age_s is not None:
                fps_values.append(health.fps)
            age = ("—" if health.age_s is None
                   else f"{health.age_s:.1f}s")
            state = self._last_status.get(
                slot, "CONNECTING" if slot in self._active else "IDLE"
            )
            worker = self._active.get(slot)
            producer = worker.output_health(now) if worker is not None and hasattr(worker, "output_health") else None
            quality = quality_for_layout(self.per_page, self._single_slot is not None)
            diagnosis = diagnose_frames(health, producer, now=now, target_fps=quality.fps) if worker is not None else state
            if hasattr(self, "_soak"):
                self._soak.sample(slot, health if worker is not None else None, producer, diagnosis if worker is not None else "NO ACTIVE WORKER")
            output = f"{producer.fps:.1f}" if producer is not None else "—"
            tile.setToolTip(f"{entry.name} · CH {entry.nvr_channel}\n"
                            f"State: {tile.state_label.text()} · {state}\n"
                            f"Display: {health.fps:.1f} FPS · decoder output: {output} FPS\n"
                            f"Target: {quality.fps} FPS · frame age: {age}\n"
                            f"Queue: {self._queue_ms.get(slot, '—')} ms · "
                            f"Worker to first frame: {self._first_frame_ms.get(slot, '—')} ms\n{diagnosis}")
            lines.append(
                f"CH {entry.nvr_channel or '-':>2} · {entry.nvr_group} · "
                f"{health.fps:>4.1f} FPS · output {output} · age {age:>5} · {diagnosis}"
            )
        mean = sum(fps_values) / len(fps_values) if fps_values else 0.0
        lines.insert(
            1,
            f"Visible: {len(self._visible_tiles)} · Active: {len(self._active)}"
            f" · Connecting: {len(self._starting_hosts)}"
            f" · Average display FPS: {mean:.1f} · Stale: {stale}"
        )
        if hasattr(self, "_soak"):
            self._soak.emit("wall_sample", resources=self._resource_summary, state=f"active={len(self._active)} retiring={len(self._retiring)} stale={stale}")
        self._last_diagnostics_text = "\n".join(lines)
        self.wall_stats.setToolTip(self._last_diagnostics_text)
        self._update_wall_loading_summary(stale)

    def _check_stalls(self) -> None:
        now = time.monotonic()
        for slot, worker in list(self._active.items()):
            last = worker.last_frame_at or self._started.get(slot, now)
            if (now-last) >= STALL_SECONDS and slot not in self._timing_out:
                self._timing_out.add(slot)
                tile = self._visible_tiles.get(slot)
                if tile is not None:
                    tile.show_status("STALLED · STOPPING STREAM")
                self._last_status[slot] = "NO DECODER OUTPUT" if worker.last_frame_at else "FIRST FRAME TIMEOUT"
                worker.request_stop()
        if self._closing or self._retiring:
            return
        for slot, due in list(self._retry_due.items()):
            if len(self._active) >= MAX_ACTIVE:
                break
            if due > now or slot in self._active:
                continue
            target = self._retry_targets.get(slot)
            if (target is None or self._closing
                    or slot not in self._visible_tiles):
                self._retry_due.pop(slot, None)
                continue
            source, phase = target
            host = self._source_host(source, slot)
            if host in self._auth_blocked_hosts:
                self._retry_due.pop(slot, None)
                self._retry_targets.pop(slot, None)
                self._visible_tiles[slot].show_status("AUTHENTICATION REJECTED · CHECK NVR ACCOUNT")
                continue
            if self._host_cooldowns.get(host, 0.0) > now:
                self._retry_due[slot] = self._host_cooldowns[host]
                continue
            if source is not None and source.protocol != "demo":
                if not self._connection_eligible(host, now):
                    continue
                self._reserve_connection(slot, host, now)
            self._launch(slot, source, phase)

    def _worker_finished(self, worker: Worker) -> None:
        slot = worker.camera_index
        self._retiring.discard(worker)
        if self._active.get(slot) is worker:
            self._release_connect_slot(slot)
            del self._active[slot]
            if hasattr(self, "_soak"):
                self._soak.emit("worker_exit", slot)
            self._started.pop(slot, None)
            self._timing_out.discard(slot)
            if not self._closing and slot in self._visible_tiles:
                tile = self._visible_tiles[slot]
                status = self._last_status.get(slot, "DISCONNECTED")
                if self._auto_session and slot in self._auto_inflight:
                    if status in AUTH_FAILURES:
                        self._auto_failed_host(
                            self._auto_inflight[slot],
                            f"{status} · STARTUP STOPPED",
                        )
                    elif slot == self._auto_wait_slot:
                        self._auto_failed_probe(slot, status)
                    else:
                        self._auto_failed_channel(slot, status)
                    return
                if status in AUTH_FAILURES:
                    tile.show_status("AUTHENTICATION REJECTED · CHECK NVR ACCOUNT")
                    self._retry_targets.pop(slot, None)
                elif slot in self._retry_targets:
                    # Preserve the underlying safe diagnostic token. Previously
                    # every failed connection was overwritten by DISCONNECTED,
                    # making all 16 tiles look like an identical unknown error.
                    reason = status if status not in ("LIVE", "STOPPED") else "DISCONNECTED"
                    attempt = self._retry_attempts.get(slot, 0)
                    if attempt < len(RETRY_DELAYS_S):
                        self._retry_attempts[slot] = attempt + 1
                        delay = RETRY_DELAYS_S[attempt]
                        if reason in {
                            "MONITOR REJECTED", "NVR MONITOR REJECTED",
                            "NVR CLAIM FAILED", "NVR MONITOR START FAILED",
                        }:
                            # Device may have exhausted monitor slots. Longer
                            # cooldown is safer than cycling logins rapidly.
                            delay = max(delay, CAPACITY_BACKOFF_S)
                            self._host_cooldowns[
                                self._source_host(
                                    self._retry_targets[slot][0], slot
                                )
                            ] = time.monotonic() + delay
                        self._retry_due[slot] = time.monotonic() + delay
                        tile.show_status(
                            f"{reason} · RETRY {attempt + 1}/"
                            f"{len(RETRY_DELAYS_S)} IN {delay:g}s"
                        )
                    else:
                        tile.show_status(f"{reason} · RETRY LIMIT REACHED")
                        self._retry_targets.pop(slot, None)
        if self._closing:
            if not self._active and not self._retiring:
                QTimer.singleShot(0, self.close)
        else:
            self._start_pending()
        self._update_info()

    def _update_wall_loading_summary(self, stale=None) -> None:
        if not hasattr(self, "wall_stats"):
            return
        live = sum(tile._live for tile in self._visible_tiles.values())
        queued = sum(tile.loading_state == "QUEUED" for tile in self._visible_tiles.values())
        linking = sum(tile.loading_state == "LINKING" for tile in self._visible_tiles.values())
        retry = sum(tile.loading_state == "RETRY" for tile in self._visible_tiles.values())
        assigned = sum(self._camera_for_slot(slot) is not None for slot in self._visible_tiles)
        parts = [f"{live}/{assigned} live"]
        if linking:
            parts.append(f"{linking} connecting")
        if queued:
            parts.append(f"{queued} queued")
        if retry:
            parts.append(f"{retry} retrying")
        if stale is None:
            stale = sum(tile.state_label.text().endswith("STALE") for tile in self._visible_tiles.values())
        alerts = sum(tile.state_label.text().endswith("ALERT") for tile in self._visible_tiles.values())
        if stale:
            parts.append(f"{stale} stale")
        if alerts:
            parts.append(f"{alerts} unavailable")
        summary = " · ".join(parts)
        if self.wall_stats.text() != summary:
            self.wall_stats.setText(summary)

    def _update_info(self) -> None:
        # Live progress belongs to the wall only; keep the heading free of duplicates.
        if self._inline_editor is None:
            self.info_label.clear()
            self.info_label.setToolTip("")
        self._update_wall_loading_summary()

    def stop_streams(self, *, keep_mode: bool = False) -> None:
        if hasattr(self, "_soak"):
            self._soak.end_all()
        if not keep_mode:
            self._cancel_auto_start()
        if not keep_mode:
            self._playing_profiles = False
            self._demo_count = 0
        self._pending = None
        self._connect_timer.stop()
        self._starting_hosts.clear()
        self._frame_telemetry.clear()
        if not keep_mode:
            self._connection_due = 0.0
            self._host_last_launch.clear()
            self._last_launch_host = None
        self._phases.clear()
        self._started.clear()
        self._first_frame_ms.clear()
        self._queued_at.clear()
        self._queue_ms.clear()
        self._timing_out.clear()
        self._retry_due.clear()
        self._retry_attempts.clear()
        self._retry_targets.clear()
        self._last_status.clear()
        for worker in self._active.values():
            worker.request_stop()
            self._retiring.add(worker)
        self._active.clear()
        for tile in self._visible_tiles.values():
            tile.show_status("NOT CONNECTED")
        self._update_info()
        if not keep_mode and not self._closing:
            self._sync_rotation()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._inline_editor is not None:
            editor = self._inline_editor
            if editor.dirty() and QMessageBox.question(self,"Discard changes?","Close without saving the preset?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._close_inline_preset()
        try:
            self._remember_sidebar_ratio()
            width = self._expanded_sidebar_width if self.sidebar.isHidden() else self.sidebar.width()
            save_sidebar_preference(
                self._views_collapsed, self._cameras_collapsed, self._views_percent,
                width=max(230, min(520, width)),
                rail_collapsed=self.sidebar.isHidden(),
                preset_search_open=self.preset_search_button.isChecked(),
                collapsed_hosts=self.tree.collapsed_groups(),
            )
        except (OSError, ValueError):
            pass  # UI preference failure must not prevent closing the viewer.
        if not self._closing:
            try:
                save_last_session(self._custom_view_id,
                                  0 if self._group_filter is not None else self.page,
                                  self.rotate_button.isChecked())
            except (OSError, ValueError):
                pass
        self._closing = True
        self._flush_verification()
        self.timer.stop()
        self.countdown_timer.stop()
        self.frame_timer.stop()
        self.health_timer.stop()
        self._connect_timer.stop()
        self.search_timer.stop()
        self.stop_streams()
        if self._retiring:
            event.ignore()
        else:
            if hasattr(self, "_soak"):
                self._soak.close()
            event.accept()


def main() -> int:
    smoke = sys.argv[1:] == ["--offline-smoke"]
    if smoke:
        from PyQt6.QtCore import QStandardPaths
        from .local_store import default_profile_path
        QStandardPaths.setTestModeEnabled(True)
        if default_profile_path().exists():
            return 2  # Never start a smoke test with a saved camera inventory.
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CamWall.Desktop")
    app = QApplication([sys.argv[0]] if smoke else sys.argv)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(app_icon())
    window = CamWallWindow()
    window.show()
    if smoke:
        QTimer.singleShot(1000, window.close)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
