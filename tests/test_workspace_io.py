"""Offline workspace interchange and merge tests using synthetic inventory."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from camwall.workspace_io import build_workspace, read_workspace, write_workspace, plan_merge, commit_merge
from camwall.layout_store import LayoutLibrary, camera_key, load_layouts
from camwall.display_names import DisplayNames, load_names
from camwall.local_store import load_profiles
from camwall.onboarding import NVRSetup
from camwall.profiles import NVRConfig


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.profile = NVRSetup("test.invalid", "dahua", "test", "synthetic-secret", 1, 4)
        self.names = DisplayNames({camera_key("test.invalid", 1): "Entrance"})
        self.layouts = LayoutLibrary()
        view = self.layouts.new_view("Front", 4)
        view.pages[0][0] = camera_key("test.invalid", 1)
        self.layouts.rotation_ids = [view.id]
        self.layouts.rotation_mode = "presets"
        self.layouts.rotation_minutes = 10
        self.layouts.startup_id = view.id
        self.workspace = build_workspace([self.profile], self.names, self.layouts)

    def test_roundtrip_and_commit(self):
        path = self.root / "demo.camwall"
        write_workspace(path, self.workspace)
        self.assertNotIn(b"synthetic-secret", path.read_bytes())
        loaded = read_workspace(path)
        self.assertEqual(loaded, self.workspace)
        plan = plan_merge(loaded, [], {}, DisplayNames(), LayoutLibrary())
        self.assertEqual(plan.missing, 0)
        self.assertEqual(plan.new_views, 1)
        commit_merge(plan, self.root)
        self.assertEqual(load_layouts(self.root / "camera-layouts.json"), self.layouts)
        self.assertEqual(load_names(self.root / "camera-display-names.json"), self.names)
        self.assertEqual(load_profiles(self.root / "nvr-profiles.json")[0].host, self.profile.host)

    def test_merge_preserves_login_and_is_idempotent(self):
        login = NVRConfig("dahua", "test", "synthetic-secret")
        plan = plan_merge(self.workspace, [self.profile], {self.profile.host: login},
                          self.names, self.layouts)
        self.assertEqual(plan.logins[self.profile.host], login)
        self.assertEqual(plan.layouts, self.layouts)
        self.assertEqual(plan.new_views, 0)
        self.assertEqual(plan.updated_views, 0)

    def test_recorder_conflict(self):
        old = NVRSetup("test.invalid", "dvrip", "test", "", 1, 4)
        with self.assertRaises(ValueError):
            plan_merge(self.workspace, [old], {}, self.names, self.layouts)

    def test_preset_only_preserves_missing_reference(self):
        workspace = build_workspace([], self.names, self.layouts, include_inventory=False)
        plan = plan_merge(workspace, [], {}, DisplayNames(), LayoutLibrary())
        self.assertEqual(plan.missing, 1)
        self.assertEqual(plan.layouts, self.layouts)

    def test_invalid_file(self):
        path = self.root / "invalid.camwall"
        write_workspace(path, self.workspace)
        doc = json.loads(path.read_text())
        doc["version"] = 999
        path.write_text(json.dumps(doc))
        with self.assertRaises(ValueError):
            read_workspace(path)
        doc["version"] = 1
        doc["inventory"]["recorders"][0]["password"] = "not-allowed"
        path.write_text(json.dumps(doc))
        with self.assertRaises(ValueError):
            read_workspace(path)

    def test_rollback(self):
        plan = plan_merge(self.workspace, [], {}, DisplayNames(), LayoutLibrary())
        commit_merge(plan, self.root)
        before = {p.name: p.read_bytes() for p in self.root.glob("*.json")}
        changed = plan_merge(self.workspace, [], {}, DisplayNames(), LayoutLibrary())
        changed.layouts.views[0].name = "Changed"
        from camwall import workspace_io
        original = workspace_io.os.replace
        def fail_once(src, dst):
            if Path(src).parent.name.startswith(".workspace-stage-") and Path(dst).name == "camera-layouts.json":
                raise OSError("synthetic failure")
            return original(src, dst)
        with patch("camwall.workspace_io.os.replace", side_effect=fail_once):
            with self.assertRaises(OSError):
                commit_merge(changed, self.root)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.root.glob("*.json")})
