import io
import unittest

from camwall.profiles import MAX_CAMERAS, read_profiles_csv


class CameraProfileTests(unittest.TestCase):
    def test_load_valid_profiles(self):
        source = io.StringIO(
            "name,rtsp_url\n"
            "Entry 01,rtsp://example.invalid/stream1\n"
            "Entry 02,rtsp://example.invalid/stream2\n"
        )
        profiles = read_profiles_csv(source)
        self.assertEqual(len(profiles), 2)
        self.assertEqual(profiles[0].name, "Entry 01")

    def test_reject_bad_format_without_leaking_urls(self):
        for text in [
            "name,ip\nCAM,example.invalid\n",
            "name,rtsp_url\nCAM,http://example.invalid\n",
            "name,rtsp_url\n,rtsp://example.invalid\n",
        ]:
            with self.subTest(text=text.splitlines()[0]):
                with self.assertRaises(ValueError) as error:
                    read_profiles_csv(io.StringIO(text))
                self.assertNotIn("example.invalid", str(error.exception))

    def test_reject_more_than_limit(self):
        source = io.StringIO("name,rtsp_url\n" + "A,rtsp://example.invalid/x\n" * (MAX_CAMERAS + 1))
        with self.assertRaises(ValueError):
            read_profiles_csv(source)

    def test_no_csv_import_writes(self):
        source = io.StringIO("name,rtsp_url\nExample,rtsp://example.invalid/x\n")
        self.assertEqual(len(read_profiles_csv(source)), 1)
        self.assertFalse(source.closed)


if __name__ == "__main__":
    unittest.main()
