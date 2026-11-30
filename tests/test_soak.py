import unittest
import tempfile
import csv
from pathlib import Path
from unittest.mock import patch
from camwall.soak import SoakRecorder
from camwall.performance import FrameHealth

class SoakTest(unittest.TestCase):
    def test_journal(self):
        with tempfile.TemporaryDirectory() as folder, patch("pathlib.Path.home", return_value=Path(folder)), patch.dict("os.environ", {"CAMWALL_SOAK":"1"}):
            r = SoakRecorder()
            r.start(0,"private-host",1)
            r.sample(0,FrameHealth(8,0.1,10),None,"NORMAL")
            r.sample(0,FrameHealth(0,4,10),None,"NO DECODER OUTPUT")
            r.start(0,"private-host",1)
            r.remap({0:2})
            r.end_all()
            r.close()
            raw=r.path.read_text()
            self.assertNotIn("private-host",raw)
            with r.path.open() as f:
                rows=list(csv.DictReader(f))
            self.assertEqual([x["event"] for x in rows],["session_start","sample","sample","retry_start","planned_stop","clean_exit"])
            self.assertEqual(rows[0]["session"],rows[4]["session"])
