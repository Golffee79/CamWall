"""CamWall Control Room design tokens and component styles.

Visual direction: quiet, low-glare operator console. Cyan carries primary
actions; warm amber signals attention. No UI framework or network dependency.
"""

BACKGROUND = "#0A1018"
SURFACE = "#121D29"
SURFACE_RAISED = "#192837"
BORDER = "#293948"
TEXT = "#EAF2F7"
MUTED = "#98AABA"
ACCENT = "#56B3D0"
SUCCESS = "#6DCCA4"
WARNING = "#E7B96D"
DANGER = "#E58C8C"
INVENTORY_HOVER = "#1D3444"
INVENTORY_SELECTED = "#29485C"

APP_STYLESHEET = """
QMainWindow, QWidget#root { background: #0A1018; color: #EAF2F7; }
QWidget { font-family: 'DejaVu Sans', 'Noto Sans', sans-serif; font-size: 12px; color: #EAF2F7; }
QLabel { background: transparent; }
QLabel#brand { color: #F5F9FB; font-size: 20px; font-weight: 700; }
QLabel#subbrand { color: #98AABA; font-size: 10px; font-weight: 600; }
QLabel#pageTitle { color: #F5F9FB; font-size: 21px; font-weight: 700; }
QLabel#sectionTitle { color: #F0F6F9; font-size: 14px; font-weight: 700; }
QLabel#meta { color: #98AABA; font-size: 11px; }
QLabel#eyebrow { color: #75BED4; font-size: 10px; font-weight: 700; }
QLabel#summary { color: #B9CEDC; font-size: 12px; }
QLabel#rotateCountdown {
    color: #9FE6D5;
    background: transparent;
    border: none;
    padding: 0;
    font-weight: 700;
    font-size: 11px;
}
QWidget#monitorView QLabel#pageTitle { font-size: 18px; }
QWidget#monitorView QLabel#eyebrow { font-size: 9px; }
QWidget#monitorView QPushButton { padding-top: 5px; padding-bottom: 5px; min-height: 25px; }
QWidget#monitorView QComboBox { min-height: 26px; padding-top: 4px; padding-bottom: 4px; }

QFrame#header, QWidget#header { background: #111B26; border-bottom: 1px solid #293948; }
QWidget#sidebar, QFrame#sidebar { background: #141C26; border: none; border-right: 1px solid #263441; }
QWidget#wallContent { background: #10151D; }
QWidget#monitorView QWidget#panel { background: #1B2531; border: none; border-radius: 6px; }
QPushButton#presetRow { text-align: left; background: #1B2531; border: 1px solid transparent; border-radius: 5px; padding: 4px 8px; min-height: 20px; }
QPushButton#presetRow:checked { background: #263B49; color: #A5DFD0; }
QPushButton#presetRow:hover { background: #304957; }
QWidget#presetCard { background: transparent; border: none; }
QWidget#monitorView QPushButton#presetName {
    text-align: left; background: transparent; border: 1px solid transparent;
    border-radius: 4px; padding: 0 4px; min-height: 30px; max-height: 30px;
}
QWidget#monitorView QPushButton#presetName:checked { color: #F1F9FC; }
QWidget#monitorView QPushButton#presetName:hover,
QWidget#monitorView QPushButton#presetName:pressed { background: transparent; }
QWidget#monitorView QPushButton#presetName:focus { border-color: #80D5F1; }
QWidget#monitorView QPushButton#presetEdit,
QWidget#monitorView QPushButton#presetCancel,
QWidget#monitorView QPushButton#presetDelete {
    background: transparent; border: 1px solid transparent;
    border-radius: 4px; padding: 0px; min-height: 26px; min-width: 26px; max-height: 26px; max-width: 26px;
}
QWidget#monitorView QPushButton#presetCancel:hover,
QWidget#monitorView QPushButton#presetEdit:hover { background: #294A5C; border-color: #52748C; }
QWidget#monitorView QPushButton#presetCancel:pressed,
QWidget#monitorView QPushButton#presetEdit:pressed { background: #203A4A; }
QWidget#monitorView QPushButton#presetDelete:hover { background: #512E38; border-color: #A85D68; }
QWidget#monitorView QPushButton#presetDelete:pressed { background: #753642; border-color: #B4616A; }
QWidget#monitorView QPushButton#presetCancel:focus,
QWidget#monitorView QPushButton#presetEdit:focus { border-color: #80D5F1; }
QWidget#monitorView QPushButton#presetDelete:focus { border-color: #FFC1C9; }
QWidget#monitorView QPushButton#presetCancel:disabled,
QWidget#monitorView QPushButton#presetDelete:disabled,
QWidget#monitorView QPushButton#presetEdit:disabled { background: transparent; border-color: transparent; }
QWidget#monitorView QPushButton#editorRemove {
    background: transparent; border: 1px solid transparent; border-radius: 4px;
    padding: 0; min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px;
}
QWidget#monitorView QPushButton#editorRemove:hover { background: #512E38; color: #F3B7BC; }
QPushButton#newPreset { background: #31574F; color: #C8F0E3; border: 1px solid #416A60; border-radius: 5px; }
QPushButton#newPreset:hover { background: #3E7165; }
QScrollArea#presetScroll, QScrollArea#presetScroll > QWidget > QWidget { background: #141C26; }
/* Qt splitter orientation describes panel arrangement, not line direction.
   Use centered gradients to keep the visible divider 1px while retaining
   an 8px drag target on both axes. */
QSplitter#sidebarSplitter::handle:vertical {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #141C26, stop:0.43 #141C26, stop:0.44 #2B3B49, stop:0.56 #2B3B49, stop:0.57 #141C26, stop:1 #141C26);
}
QSplitter#sidebarSplitter::handle:vertical:hover,
QSplitter#sidebarSplitter::handle:vertical:pressed {
    background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #141C26, stop:0.43 #141C26, stop:0.44 #83CDBD, stop:0.56 #83CDBD, stop:0.57 #141C26, stop:1 #141C26);
}
QSplitter#monitorSplitter::handle:horizontal {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #141C26, stop:0.43 #141C26, stop:0.44 #2B3B49, stop:0.56 #2B3B49, stop:0.57 #10151D, stop:1 #10151D);
}
QSplitter#monitorSplitter::handle:horizontal:hover,
QSplitter#monitorSplitter::handle:horizontal:pressed {
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #141C26, stop:0.43 #141C26, stop:0.44 #83CDBD, stop:0.56 #83CDBD, stop:0.57 #10151D, stop:1 #10151D);
}
QWidget#panel, QFrame#panel { background: #121D29; border: 1px solid #293948; border-radius: 12px; }
QWidget#deviceCard, QFrame#deviceCard { background: #192837; border: 1px solid #2E4252; border-radius: 11px; }
/* Stable 2px outlines: hover only changes contrast, never width or geometry. */
QFrame#recorderRow {
    background: #121D29;
    border: 2px solid #34536A;
    border-radius: 10px;
}
QFrame#recorderRow:hover {
    background: #1A3041;
    border: 2px solid #65BBD6;
}
QFrame#recorderHeader { background: #101A26; border-bottom: 1px solid #293948; }
QCheckBox { color: #BCD2DF; spacing: 7px; }
QCheckBox::indicator { width: 17px; height: 17px; border: 1px solid #678297; border-radius: 4px; background: #121F2B; }
QCheckBox::indicator:checked { background: #3B91AE; border-color: #75C8E1; }
QCheckBox::indicator:checked:hover { background: #64BDD8; }
QMenu { background: #192837; border: 1px solid #456579; padding: 5px; }
QMenu::item { padding: 8px 20px; }
QMenu::item:selected { background: #29485C; }
QWidget#emptyState { background: #121D29; border: 1px dashed #365165; border-radius: 14px; }
QPushButton {
    background: #192837; color: #DAE8F0; border: 1px solid #304456;
    border-radius: 8px; min-height: 25px; padding: 6px 12px;
}
QPushButton:hover { background: #263D50; border-color: #52748C; }
QPushButton:pressed { background: #34546B; }
QPushButton:disabled { color: #6C7E8F; background: #131D28; border-color: #22313D; }
QPushButton:focus { border: 1px solid #80D5F1; }
QPushButton#primary { background: #3B91AE; color: #07141A; font-weight: 700; border: 1px solid #59BAD8; }
QPushButton#primary:hover { background: #64BDD8; }
/* Semantic filled actions. Stable 2px border in every interaction state.
   Bulk and single-record Delete intentionally share one danger palette. */
QPushButton#danger, QPushButton#rowDelete {
    color: #FFF7F7;
    background: #934853;
    border: 2px solid #B4616A;
    border-radius: 8px;
    font-weight: 700;
}
QPushButton#danger { padding: 5px 12px; }
QPushButton#rowDelete { padding: 5px 11px; }
QPushButton#danger:hover, QPushButton#rowDelete:hover {
    color: #FFFFFF;
    background: #B15863;
    border: 2px solid #ED94A1;
}
QPushButton#danger:pressed, QPushButton#rowDelete:pressed {
    background: #753642;
    border: 2px solid #B4616A;
}
QPushButton#danger:focus, QPushButton#rowDelete:focus {
    border: 2px solid #FFC1C9;
}
QPushButton#danger:disabled, QPushButton#rowDelete:disabled {
    color: #768A97;
    background: #192837;
    border: 2px solid #304456;
}

QPushButton#rowEdit {
    color: #FFFFFF;
    background: #2B5B7A;
    border: 2px solid #568FAE;
    border-radius: 8px;
    font-weight: 700;
    padding: 5px 11px;
}
QPushButton#rowEdit:hover {
    color: #FFFFFF;
    background: #347097;
    border: 2px solid #8ED4F4;
}
QPushButton#rowEdit:pressed { background: #214862; border: 2px solid #568FAE; }
QPushButton#rowEdit:focus { border: 2px solid #AFE6FF; }

QPushButton#rowMonitor {
    color: #FFFFFF;
    background: #226D68;
    border: 2px solid #38948A;
    border-radius: 8px;
    font-weight: 700;
    padding: 5px 11px;
}
QPushButton#rowMonitor:hover {
    color: #FFFFFF;
    background: #2A857D;
    border: 2px solid #79D8CA;
}
QPushButton#rowMonitor:pressed { background: #1A5752; border: 2px solid #38948A; }
QPushButton#rowMonitor:focus { border: 2px solid #A0EEE0; }

QPushButton#nav { background: transparent; border: 1px solid transparent; font-weight: 600; padding: 5px 14px; min-height: 23px; }
QPushButton#nav:checked { background: #244055; color: #8DD6ED; border-color: #35566B; }
QPushButton#nav:hover { background: #1B3446; }
QPushButton#ghost { background: transparent; border: 1px solid transparent; }
QPushButton#ghost:hover { background: #233746; }
QWidget#monitorView QPushButton#sidebarSection {
    background: transparent; border: 1px solid transparent; border-radius: 5px;
    text-align: left; color: #75BED4; font-size: 9px; font-weight: 700;
    padding: 0 2px; min-height: 32px; max-height: 32px;
}
QWidget#monitorView QPushButton#sidebarSection:hover { background: #1D3444; }
QWidget#monitorView QPushButton#sidebarSection:focus { border-color: #80D5F1; }
QWidget#monitorView QPushButton#sidebarAction {
    background: transparent; border: 1px solid transparent;
    border-radius: 4px; color: #DCEAF3;
    font-size: 10px; font-weight: 400;
    padding: 2px 5px; min-height: 19px; max-height: 19px;
}
QWidget#monitorView QPushButton#sidebarAction:checked,
QWidget#monitorView QPushButton#sidebarAction:hover { background: #233746; }
QWidget#monitorView QPushButton#sidebarAction:pressed { background: #34546B; }
QWidget#monitorView QPushButton#sidebarAction:focus { border-color: #80D5F1; }
QWidget#monitorView QPushButton#sidebarAction:disabled { background: transparent; color: #6C7E8F; border-color: transparent; }
QWidget#monitorView QPushButton#presetBulkDelete {
    background: transparent; border: 1px solid transparent;
    border-radius: 4px; color: #F3B7BC;
    font-size: 10px; font-weight: 400;
    padding: 2px 5px; min-height: 19px; max-height: 19px;
}
QWidget#monitorView QPushButton#presetBulkDelete:hover { background: #512E38; border-color: #A85D68; }
QWidget#monitorView QPushButton#presetBulkDelete:pressed { background: #753642; }
QWidget#monitorView QPushButton#presetBulkDelete:focus { border-color: #FFC1C9; }
QWidget#monitorView QPushButton#presetBulkDelete:disabled { background: transparent; color: #6C7E8F; border-color: transparent; }


QLineEdit, QComboBox, QSpinBox {
    background: #121F2B; color: #EAF2F7; border: 1px solid #33485A;
    border-radius: 7px; padding: 5px 9px; selection-background-color: #317D9D;
    min-height: 26px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border: 1px solid #56B3D0; }
QComboBox { padding-right: 29px; }
QComboBox::drop-down { background: #22394B; border-left: 1px solid #33485A; width: 29px; border-top-right-radius: 6px; border-bottom-right-radius: 6px; }
QComboBox::down-arrow { image: none; width: 0px; height: 0px; }
QComboBox:hover::drop-down { background: #2B4C61; }
QComboBox:disabled {
    background: #111A24; color: #657789; border-color: #233340;
}
QComboBox:disabled::drop-down {
    background: #172430; border-left: 1px solid #233340;
}
QComboBox QAbstractItemView { background: #192837; color: #EAF2F7; selection-background-color: #27516B; }
QScrollArea { background: #0A1018; border: none; }
QScrollArea > QWidget > QWidget { background: #0A1018; }
QScrollBar:vertical { width: 8px; background: #101A26; }
QScrollBar::handle:vertical { background: #334A5B; border-radius: 4px; min-height: 28px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QTreeWidget { background: transparent; border: 0px; color: #D7E6EE; outline: none; }
QTreeWidget::item { padding: 8px 6px; border-radius: 6px; }
QTreeWidget::item:hover { background: #1D3444; }
QTreeWidget::item:selected { background: #29485C; color: #F1F9FC; }
QTreeWidget::branch { image: none; border: none; background: transparent; }
QTreeWidget::branch:selected { image: none; border: none; background: transparent; }
QTreeWidget::item:focus { outline: none; border: 0px; }
QHeaderView::section { background: #101A26; color: #97AFBF; border: none; }
QToolTip { background: #192837; color: #EAF2F7; border: 1px solid #33485A; }
QMessageBox, QDialog { background: #111B26; }
"""

# Recorder rows share a low-noise style; bulk selections are explicit.
# Avoid custom item branch icons to prevent GTK/Qt focus artifacts.


# Explicit local QSS for buttons inside QScrollArea's viewport. Qt's style
# cascade under styled scroll-area descendants is platform-dependent.
# Keep this consistent with the application-wide row action palette.
def _filled_action(base: str, border: str, hover: str, hover_border: str,
                   pressed: str, focus_border: str) -> str:
    return f"""
    QPushButton {{
        color: #FFFFFF;
        background: {base};
        border: 2px solid {border};
        border-radius: 8px;
        font-weight: 700;
        padding: 5px 11px;
        min-height: 25px;
    }}
    QPushButton:hover {{
        color: #FFFFFF; background: {hover};
        border: 2px solid {hover_border};
    }}
    QPushButton:pressed {{
        background: {pressed}; border: 2px solid {border};
    }}
    QPushButton:focus {{ border: 2px solid {focus_border}; }}
    """


RECORDER_ACTION_STYLES = {
    "edit": _filled_action("#2B5B7A", "#568FAE", "#347097", "#8ED4F4",
                           "#214862", "#AFE6FF"),
    "monitor": _filled_action("#226D68", "#38948A", "#2A857D", "#79D8CA",
                              "#1A5752", "#A0EEE0"),
    "delete": _filled_action("#934853", "#B4616A", "#B15863", "#ED94A1",
                             "#753642", "#FFC1C9"),
}
