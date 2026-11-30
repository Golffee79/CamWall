import tempfile
import unittest
from pathlib import Path
from camwall.layout_store import LayoutLibrary, save_layouts, load_layouts, camera_key
from camwall.rotation import playlist_views, next_page
from camwall.frame_pacing import FramePacer

class PlaylistTests(unittest.TestCase):
    def test_roundtrip_and_deletion(self):
        lib = LayoutLibrary()
        a = lib.new_view("A", 4)
        b = lib.new_view("B", 9)
        a.pages[0][3] = camera_key("a.invalid", 1)
        lib.rotation_mode = "both"
        lib.rotation_ids = [b.id, a.id]
        lib.startup_id = a.id
        lib.rotation_minutes = 10
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"layouts.json"
            save_layouts(lib,p)
            restored = load_layouts(p)
            self.assertEqual(restored,lib)
            restored.remove(a.id)
            self.assertEqual(restored.rotation_ids,[b.id])
            self.assertIsNone(restored.startup_id)
            restored.validate()

    def test_sequence_and_wrap(self):
        counts={"a":2,"b":1,None:3}
        expected=[("a",1),("b",0),(None,0),(None,1),(None,2),("a",0)]
        step=("a",0)
        for result in expected:
            step=next_page(["a","b",None],*step,counts)
            self.assertEqual(step,result)
        self.assertEqual(next_page(["a","b"],"a",0,{"a":0,"b":1}),("b",0))
        self.assertIsNone(next_page(["a"],"a",0,{"a":0}))

    def test_mode_filters_deleted_or_unavailable(self):
        lib=LayoutLibrary(rotation_mode="both",rotation_ids=["b","a"])
        self.assertEqual(playlist_views(lib,None,["a"],True),["a",None])
        lib.rotation_mode="presets"
        self.assertEqual(playlist_views(lib,None,["a"],True),["a"])
        lib.rotation_mode="all"
        self.assertEqual(playlist_views(lib,"a",["a"],True),[None])

    def test_once_stops_at_last_page(self):
        self.assertEqual(next_page(["a","b"],"a",0,{"a":1,"b":1},loop=False),("b",0))
        self.assertIsNone(next_page(["a","b"],"b",0,{"a":1,"b":1},loop=False))

    def test_dialog_order_and_modes(self):
        from PyQt6.QtWidgets import QApplication
        from camwall.playlist_dialog import PlaylistDialog
        app = QApplication.instance() or QApplication([])
        lib = LayoutLibrary()
        a = lib.new_view("A",4)
        b = lib.new_view("B",9)
        d = PlaylistDialog(lib,(5,10,15,20,25,30))
        d.mode.setCurrentIndex(d.mode.findData("presets"))
        self.assertFalse(d.save.isEnabled())
        d.available.setCurrentRow(0)
        d.add_selected()
        d.available.setCurrentRow(0)
        d.add_selected()
        d.move_selected(-1)
        self.assertEqual(d.ordered_ids(),[b.id,a.id])
        d.end.setCurrentIndex(d.end.findData("once"))
        self.assertEqual(d.updated_library().rotation_mode,"once")
        self.assertEqual(d.updated_library().rotation_ids,[b.id,a.id])
        self.assertEqual(lib.rotation_ids,[])
        d.close()

    def test_playlist_actions_and_numbering(self):
        from PyQt6.QtWidgets import QApplication, QDialog
        from camwall.playlist_dialog import PlaylistDialog
        app = QApplication.instance() or QApplication([])
        lib = LayoutLibrary()
        a = lib.new_view("Entrance",4)
        b = lib.new_view("Warehouse",9)
        d = PlaylistDialog(lib,(5,10,15,20,25,30))
        d.mode.setCurrentIndex(d.mode.findData("presets"))
        for button in (d.add_button,d.remove_button,d.up,d.down,d.cancel,d.save):
            self.assertFalse(button.icon().isNull())
        self.assertFalse(d.save.isEnabled())
        d.available.setCurrentRow(0)
        d.add_selected()
        self.assertEqual(d.order.item(0).text(),"1.  Entrance")
        d.available.setCurrentRow(0)
        d.add_selected()
        self.assertEqual(d.order.item(1).text(),"2.  Warehouse")
        d.up.click()
        self.assertEqual(d.order.item(0).text(),"1.  Warehouse")
        self.assertEqual(d.ordered_ids(),[b.id,a.id])
        d.remove_button.click()
        self.assertEqual(d.order.item(0).text(),"1.  Entrance")
        d.cancel.click()
        self.assertEqual(d.result(),QDialog.DialogCode.Rejected)
        self.assertEqual(lib.rotation_ids,[])

    def test_dialog_height_tracks_visible_mode(self):
        from PyQt6.QtWidgets import QApplication
        from camwall.playlist_dialog import PlaylistDialog
        app = QApplication.instance() or QApplication([])
        lib = LayoutLibrary()
        lib.new_view("Example", 4)
        d = PlaylistDialog(lib,(5,10,15,20,25,30))
        d.show()
        app.processEvents()
        compact = d.height()
        self.assertLess(compact, 320)
        d.mode.setCurrentIndex(d.mode.findData("presets"))
        app.processEvents()
        self.assertGreater(d.height(), compact + 120)
        d.mode.setCurrentIndex(d.mode.findData("all"))
        app.processEvents()
        self.assertLess(d.height(), 320)
        d.close()

    def test_clear_order_keeps_saved_presets_and_requires_confirmation(self):
        from unittest.mock import patch
        from PyQt6.QtWidgets import QApplication, QMessageBox
        from camwall.playlist_dialog import PlaylistDialog
        app = QApplication.instance() or QApplication([])
        lib = LayoutLibrary()
        a = lib.new_view("A", 4)
        b = lib.new_view("B", 9)
        lib.rotation_mode = "presets"
        lib.rotation_ids = [a.id, b.id]
        d = PlaylistDialog(lib, (5,10,15,20,25,30))
        self.assertTrue(d.clear_button.isEnabled())
        self.assertFalse(d.order.item(0).icon().isNull())
        self.assertEqual(d.width(), 560)
        self.assertEqual(d.order.height(), 196)
        with patch("camwall.playlist_dialog.QMessageBox.question", return_value=QMessageBox.StandardButton.No):
            d.clear_button.click()
        self.assertEqual(d.ordered_ids(), [a.id, b.id])
        with patch("camwall.playlist_dialog.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            d.clear_button.click()
        self.assertEqual(d.ordered_ids(), [])
        self.assertFalse(d.clear_button.isEnabled())
        self.assertFalse(d.save.isEnabled())
        self.assertEqual(d.available.count(), 2)
        self.assertEqual(lib.rotation_ids, [a.id, b.id])
        d.add_selected()
        self.assertTrue(d.save.isEnabled())
        d.close()

class PacerTests(unittest.TestCase):
    def test_15fps_source_to_8fps_target(self):
        p=FramePacer(8)
        count=sum(p.allow(i/15) for i in range(900))
        self.assertTrue(475 <= count <= 485,count)

    def test_no_catchup_burst_after_stall(self):
        p=FramePacer(8)
        self.assertTrue(p.allow(0))
        self.assertTrue(p.allow(10))
        self.assertFalse(p.allow(10.001))

    def test_source_slower_than_target(self):
        p=FramePacer(8)
        self.assertEqual(sum(p.allow(i/5) for i in range(100)),100)
