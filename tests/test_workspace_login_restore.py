"""Encrypted workspace login consent and restart, using an isolated fake vault."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication
from camwall.app import CamWallWindow, QMessageBox
from camwall import credential_store
from camwall.workspace_io import Workspace, write_encrypted_workspace, commit_merge
from camwall.inventory_io import Inventory, Recorder
from camwall.layout_store import LayoutLibrary
from camwall.local_store import load_profiles, save_profiles

class WorkspaceLoginRestoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_encrypted_import_remember_and_restore(self):
        for consent, unavailable in ((True,False),(False,False),(True,True)):
            with self.subTest(consent=consent, unavailable=unavailable), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                file=root/"transfer.camwall"
                profile_file=root/"nvr-profiles.json"
                host="fixture.invalid"
                write_encrypted_workspace(file,Workspace(Inventory([Recorder(host,"dahua",1,2,"fixture-user","fake-secret")],{}),LayoutLibrary()),"synthetic passphrase")
                vault={}
                def remember(h,u,p):
                    if unavailable:
                        raise credential_store.CredentialUnavailable("fixture unavailable")
                    vault[h]=(u,p)
                with patch("camwall.app.load_profiles",side_effect=lambda:load_profiles(profile_file)), patch("camwall.app.save_profiles",side_effect=lambda p:save_profiles(p,profile_file)), patch("camwall.app.commit_merge",side_effect=lambda p:commit_merge(p,root)), patch("camwall.app.load_auto_connect_preference",return_value=False), patch("camwall.app.review_workspace",return_value=(True, consent)), patch("camwall.app.QMessageBox.information"), patch("camwall.app.QMessageBox.warning") as warn, patch("camwall.app.save_verified_hosts"), patch("camwall.app.save_verified_channels"), patch.object(credential_store,"remember",side_effect=remember), patch.object(credential_store,"recall",side_effect=vault.get):
                    w=CamWallWindow()
                    try:
                        self.assertTrue(w.import_workspace(str(file),passphrase="synthetic passphrase"))
                        self.assertEqual(w._nvr_logins[host].password,"fake-secret")
                        self.assertEqual(load_profiles(profile_file)[0].remember_password,consent and not unavailable)
                        self.assertNotIn("fake-secret",profile_file.read_text())
                        self.assertEqual(warn.called,unavailable)
                    finally:
                        w.close()
                    w=CamWallWindow()
                    try:
                        self.assertEqual(w._nvr_logins[host].password,"fake-secret" if consent and not unavailable else "")
                    finally:
                        w.close()
