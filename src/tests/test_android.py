import io
import os
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from yoink import android


class DetectionTests(unittest.TestCase):
    def test_termux_version(self):
        with mock.patch.dict(os.environ, {"TERMUX_VERSION": "1"}, clear=True):
            self.assertTrue(android.is_termux())

    def test_termux_prefix(self):
        with mock.patch.dict(
            os.environ, {"PREFIX": "/data/data/com.termux/files/usr"}, clear=True
        ):
            self.assertTrue(android.is_termux())

    def test_regular_linux(self):
        with mock.patch.dict(os.environ, {"PREFIX": "/usr"}, clear=True):
            self.assertFalse(android.is_termux())


class StorageTests(unittest.TestCase):
    def test_public_folders_and_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            song = root / "Music" / "song.mp3"
            song.parent.mkdir()
            song.write_bytes(b"x")
            with mock.patch.object(android, "is_termux", return_value=True), \
                    mock.patch.object(android, "_storage_root", return_value=root):
                self.assertEqual(android.public_folder("Music"), root / "Music")
                self.assertEqual(android.public_folder("downloads"), root / "Download")
                self.assertTrue(android.is_public_path(song))
                self.assertFalse(android.is_public_path(Path("/tmp/elsewhere.mp3")))

    def test_non_termux_has_no_shared_storage(self):
        with mock.patch.object(android, "is_termux", return_value=False):
            self.assertIsNone(android.shared_root())
            self.assertIsNone(android.public_folder("Music"))

    def test_scan_media_prefers_termux_media_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            song = root / "Music" / "song with spaces.mp3"
            song.parent.mkdir()
            song.write_bytes(b"x")
            with mock.patch.object(android, "is_termux", return_value=True), \
                    mock.patch.object(android, "shared_root", return_value=root), \
                    mock.patch.object(
                        android.shutil,
                        "which",
                        side_effect=lambda name: "/bin/termux-media-scan"
                        if name == "termux-media-scan"
                        else None,
                    ), \
                    mock.patch.object(android.subprocess, "run") as run:
                scanned = android.scan_media([song])
            self.assertEqual(scanned, [song])
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][0], "/bin/termux-media-scan")

    def test_scan_media_falls_back_to_broadcast(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            song = root / "Music" / "song with spaces.mp3"
            song.parent.mkdir()
            song.write_bytes(b"x")
            private = Path(tmp).parent / "private-song.mp3"
            with mock.patch.object(android, "is_termux", return_value=True), \
                    mock.patch.object(android, "shared_root", return_value=root), \
                    mock.patch.object(
                        android.shutil,
                        "which",
                        side_effect=lambda name: "/bin/am" if name == "am" else None,
                    ), \
                    mock.patch.object(android.subprocess, "run") as run:
                scanned = android.scan_media([song, private])
            self.assertEqual(scanned, [song])
            command = run.call_args.args[0]
            self.assertIn("android.intent.action.MEDIA_SCANNER_SCAN_FILE", command)
            self.assertIn(song.as_uri(), command)


class BrowserServerTests(unittest.TestCase):
    def test_serve_files_serves_index_and_attachment(self):
        with tempfile.TemporaryDirectory() as tmp:
            song = Path(tmp) / "My Song.mp3"
            song.write_bytes(b"hello world")
            captured = {}

            def fake_open(url):
                captured["url"] = url
                return True

            console = mock.Mock()
            result = {}

            def run_server():
                result["ok"] = android.serve_files([song], console, timeout=5)

            with mock.patch.object(android, "open_url", side_effect=fake_open), \
                    mock.patch.object(android.sys, "stdin", io.StringIO()):
                thread = threading.Thread(target=run_server)
                thread.start()
                deadline = time.monotonic() + 3
                while "url" not in captured and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertIn("url", captured)
                base = captured["url"]
                file_url = base + "file/0"

                with urllib.request.urlopen(
                    urllib.request.Request(
                        file_url, headers={"Range": "bytes=0-4"}
                    ),
                    timeout=3,
                ) as response:
                    self.assertEqual(response.status, 206)
                    self.assertEqual(response.read(), b"hello")
                    self.assertIn("attachment", response.headers["Content-Disposition"])

                with urllib.request.urlopen(base, timeout=3) as response:
                    index = response.read().decode("utf-8")
                self.assertIn("My Song.mp3", index)
                self.assertIn("/file/0", index)

                with urllib.request.urlopen(file_url, timeout=3) as response:
                    self.assertEqual(response.read(), b"hello world")
                    self.assertEqual(response.headers["Content-Type"], "audio/mpeg")

                thread.join(timeout=3)
            self.assertFalse(thread.is_alive())
            self.assertTrue(result.get("ok"))


if __name__ == "__main__":
    unittest.main()
