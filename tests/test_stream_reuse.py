"""Synthetic worker lifecycle checks, no recorder access or credentials."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from camwall.app import CamWallWindow
from camwall.layout_store import LayoutLibrary, camera_key
from camwall.profiles import CameraEntry, Source

class StreamReuseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.entries=[CameraEntry(f"Test {i}", "fixture.invalid",None,None,"",i+1) for i in range(20)]
        lib=LayoutLibrary()
        self.a=lib.new_view("A",16)
        self.b=lib.new_view("B",16)
        self.c=lib.new_view("C",4)
        self.a.pages[0]=[camera_key(e.nvr_group,e.nvr_channel) for e in self.entries[:16]]
        self.b.pages[0]=[camera_key(e.nvr_group,e.nvr_channel) for e in self.entries[4:20]]
        self.c.pages[0]=self.b.pages[0][:4]
        for patcher in (patch("camwall.app.load_profiles",return_value=[]),
                        patch("camwall.app.load_layouts",return_value=lib),
                        patch("camwall.ui_preferences.preferences_path",return_value=Path(temp.name)/"preferences.json"),
                        patch("camwall.app.load_auto_connect_preference",return_value=False),
                        patch.object(CamWallWindow,"_nvr_for",return_value=Source("demo",""))):
            patcher.start();self.addCleanup(patcher.stop)
        self.w=CamWallWindow()
        self.w._load_entries(self.entries)
        self.w._set_custom_view(self.a.id)
        self.w.show()
        self.w.play_imported_page()
        self.settle()

    def settle(self):
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            QTest.qWait(20)
            if not self.w._pending and not self.w._retiring and all(t._live for t in self.w._visible_tiles.values()):
                return
        self.fail("Synthetic streams did not settle")

    def tearDown(self):
        self.w.close()
        deadline=time.monotonic()+8
        while self.w._retiring and time.monotonic()<deadline:
            QTest.qWait(20)
        self.assertFalse(self.w._retiring)

    def test_partial_overlap_reuses_12_and_launches_only_4(self):
        w=self.w
        original=dict(w._active)
        with patch.object(w,"_launch",wraps=w._launch) as launch:
            w._set_custom_view(self.b.id)
            self.assertEqual(len(w._active),12)
            self.assertTrue(all(w._active[i] is original[i+4] for i in range(12)))
            self.assertTrue(all(w._visible_tiles[i]._live for i in range(12)))
            self.settle()
            self.assertEqual(launch.call_count,4)
            self.assertEqual(len(w._active),16)
            self.assertTrue(all(w._active[i] is original[i+4] for i in range(12)))

    def test_quality_change_restarts_and_never_reuses_incompatible_worker(self):
        w=self.w
        original=set(w._active.values())
        w._set_custom_view(self.c.id)
        self.settle()
        self.assertEqual(len(w._active),4)
        self.assertFalse(original.intersection(w._active.values()))

    def test_stale_stream_excluded_from_reuse(self):
        w=self.w
        original=dict(w._active)
        w._frame_telemetry.forget(4)
        w._set_custom_view(self.b.id)
        self.settle()
        self.assertIsNot(w._active[0],original[4])
        self.assertIs(w._active[1],original[5])


    def test_rapid_view_switch_during_retirement_keeps_latest_view(self):
        w=self.w
        w._set_custom_view(self.b.id)
        w._set_custom_view(self.c.id)
        w._set_custom_view(self.a.id)
        self.settle()
        self.assertEqual(w._custom_view_id,self.a.id)
        self.assertEqual(len(w._active),16)
        self.assertEqual(set(w._active),set(range(16)))
        self.assertFalse(w._retiring)

    def test_hidden_pooled_tiles_release_previous_frames(self):
        w=self.w
        w._set_custom_view(self.c.id)
        self.settle()
        self.assertEqual(len(w._tile_pool),16)
        for tile in w._tile_pool[4:]:
            self.assertTrue(tile.isHidden())
            self.assertIsNone(tile._image)
            self.assertIsNone(tile.label._frame)
