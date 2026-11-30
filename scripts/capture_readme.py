"""Capture actual Qt screens with synthetic video; no network or real profiles."""
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    with tempfile.TemporaryDirectory(prefix="camwall-docs-") as home:
        for key in ("HOME", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME",
                    "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
            os.environ[key] = home
        os.environ.update(QT_QPA_PLATFORM="offscreen", CAMWALL_SOAK="0", CAMWALL_DEV_MODE="0")
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtTest import QTest
        from camwall.app import CamWallWindow
        from camwall.onboarding import NVRSetup, AddNVRDialog
        from camwall.profiles import Source
        from camwall.layout_store import LayoutLibrary, camera_key
        from camwall.display_names import DisplayNames
        from camwall.workspace_dialog import ImportDialog, ExportDialog
        from camwall.playlist_dialog import PlaylistDialog
        app = QApplication([])
        output = ROOT / "docs" / "screenshots"
        output.mkdir(parents=True, exist_ok=True)
        profiles = [NVRSetup("192.0.2.10", "dahua", "demo", "", 1, 16),
                    NVRSetup("192.0.2.20", "dvrip", "demo", "", 1, 8)]
        names = DisplayNames()
        for i, name in enumerate(("Main entrance", "Reception", "Loading bay", "Warehouse",
                                  "Parking north", "Parking south", "Office", "West gate"), 1):
            names.set_camera(profiles[0].host, i, name, f"Channel {i:02d}")
        lib = LayoutLibrary()
        for title, size in (("Main wall", 16), ("Entrances", 4)):
            view = lib.new_view(title, size)
            view.pages[0] = [camera_key(profiles[0].host, ch) for ch in range(1, size+1)]
        lib.rotation_mode = "presets"
        lib.rotation_ids = [v.id for v in lib.views]
        def grab(widget, name):
            widget.show()
            app.processEvents()
            QTest.qWait(200)
            path = output / (name + ".png")
            assert widget.grab().save(str(path)), name
            print(name, widget.width(), widget.height(), flush=True)
        with patch("camwall.app.load_profiles", return_value=[]), patch("camwall.app.load_names", return_value=names), patch("camwall.app.load_layouts", return_value=lib), patch("camwall.app.load_auto_connect_preference", return_value=False), patch.object(CamWallWindow, "_nvr_for", return_value=Source("demo", "")):
            w = CamWallWindow()
            w.resize(1440, 900)
            try:
                w._rebuild_recorder_inventory(profiles, {p.host:p.login() for p in profiles})
                grab(w, "recorders")
                for dialog, name in ((AddNVRDialog(w), "add-nvr"),
                                     (ImportDialog(w, template_callback=lambda:None), "import"),
                                     (ExportDialog(w), "export"),
                                     (PlaylistDialog(lib, (5,10,15,20,25,30), w), "playlist")):
                    grab(dialog, name)
                    dialog.close()
                w._switch_view("monitor")
                w._choose_view(0)
                w.layout_combo.setCurrentIndex(w.layout_combo.findData(16))
                w.show()
                w.play_imported_page()
                deadline = time.monotonic() + 18
                while time.monotonic() < deadline:
                    QTest.qWait(30)
                    if sum(t._live for t in w._visible_tiles.values()) == 16:
                        break
                assert sum(t._live for t in w._visible_tiles.values()) == 16, "Synthetic streams did not start"
                QTest.qWait(1200)
                grab(w, "monitor")
                w.stop_streams()
                w.open_layout_editor(view_id=lib.views[0].id)
                grab(w, "preset")
                w._cancel_inline_preset(confirm=False)
            finally:
                w.close()
                deadline = time.monotonic()+10
                while w._retiring and time.monotonic()<deadline:
                    QTest.qWait(20)
                assert not w._retiring, "Workers did not retire"


if __name__ == "__main__":
    main()
