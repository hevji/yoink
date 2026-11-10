import unittest

from yoink.console import format_bytes, format_eta


class FormatTests(unittest.TestCase):
    def test_bytes(self):
        self.assertEqual(format_bytes(0), "0 B")
        self.assertEqual(format_bytes(1024), "1.0 KiB")
        self.assertEqual(format_bytes(1024 * 1024), "1.0 MiB")
        self.assertEqual(format_bytes(None), "?")

    def test_eta(self):
        self.assertEqual(format_eta(0), "00:00")
        self.assertEqual(format_eta(65), "01:05")
        self.assertEqual(format_eta(3661), "1:01:01")
        self.assertEqual(format_eta(None), "--:--")


if __name__ == "__main__":
    unittest.main()
