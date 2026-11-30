import unittest

from camwall.pagination import get_page, page_count


class PaginationTests(unittest.TestCase):
    def test_large_camera_list(self):
        self.assertEqual(page_count(494, 16), 31)
        self.assertEqual(list(get_page(494, 16, 30).camera_indices), list(range(480, 494)))

    def test_supported_layouts(self):
        self.assertEqual(page_count(64, 16), 4)
        self.assertEqual(len(get_page(64, 16, 3).camera_indices), 16)
        with self.assertRaises(ValueError):
            page_count(64, 25)

    def test_invalid_settings(self):
        with self.assertRaises(ValueError):
            page_count(-1, 16)
        with self.assertRaises(ValueError):
            page_count(10, 7)
        with self.assertRaises(IndexError):
            get_page(10, 4, 3)


if __name__ == "__main__":
    unittest.main()
