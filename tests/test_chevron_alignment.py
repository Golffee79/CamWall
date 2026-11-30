import os
import unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication, QStyle, QStyleOptionComboBox
from PyQt6.QtCore import QRectF
from camwall.app import CamWallWindow
from camwall.onboarding import AddNVRDialog
from camwall.layout_editor import LayoutEditor
from camwall.layout_store import LayoutLibrary

class ChevronAlignmentTests(unittest.TestCase):
    def test_all_dropdowns_render_centered(self):
        app = QApplication.instance() or QApplication([])
        with patch("camwall.app.load_profiles",return_value=[]), patch(
            "camwall.app.load_auto_connect_preference",return_value=False
        ):
            w=CamWallWindow()
        d=AddNVRDialog(w)
        e=LayoutEditor(LayoutLibrary(),[],w)
        try:
            w.resize(1500,900)
            w.show(); d.show(); e.show()
            app.processEvents()
            for combo in (w.layout_combo,w.rotate_interval_combo,w.view_combo,
                          d.protocol_combo,e.views_combo,e.grid_combo):
                for enabled in (True,False):
                    combo.setEnabled(enabled)
                    app.processEvents()
                    opt=QStyleOptionComboBox()
                    combo.initStyleOption(opt)
                    r=combo.style().subControlRect(
                        QStyle.ComplexControl.CC_ComboBox,opt,
                        QStyle.SubControl.SC_ComboBoxArrow,combo)
                    self.assertEqual(combo.chevron_center(),QRectF(r).center())
                    img=combo.grab().toImage()
                    pts=[]
                    for y in range(r.top()+5,r.bottom()-4):
                        for x in range(r.left()+5,r.right()-4):
                            c=img.pixelColor(x,y)
                            if c.red()>(180 if enabled else 85) and c.green()>(180 if enabled else 100) and c.blue()>(180 if enabled else 110):
                                pts.append((x,y))
                    self.assertTrue(pts)
                    mid=(min(x for x,y in pts)+max(x for x,y in pts)+1)/2
                    self.assertLessEqual(abs(mid-QRectF(r).center().x()),1.0)
        finally:
            e.close();d.close();w.close()
            app.processEvents()
