import tempfile
import unittest
from pathlib import Path
from scripts.native_release_gate import inventory, verify


class NativeReleaseGateTests(unittest.TestCase):
    def test_empty_inventory_blocked(self):
        self.assertTrue(verify({}, {}))

    def test_unreviewed_and_changed_binary_blocked(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            binary = root / "codec.dll"
            binary.write_bytes(b"original")
            actual = inventory(root)
            self.assertTrue(verify(actual, {}))
            reviewed = {"codec.dll": dict(sha256=actual["codec.dll"], approved=True,
                        component="fixture", version="1", license="MIT",
                        upstream="https://example.invalid", evidence="fixture", reviewer="test")}
            self.assertFalse(verify(actual, reviewed))
            binary.write_bytes(b"modified")
            self.assertTrue(verify(inventory(root), reviewed))

    def test_stale_manifest_blocked(self):
        self.assertTrue(verify({}, {"old.dll": {}}))
