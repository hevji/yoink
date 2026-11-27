import base64
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from yoink import __version__, updater


def _newer_version() -> str:
    parts = [int(part) for part in __version__.split(".")]
    parts[-1] += 1
    return ".".join(str(part) for part in parts)


def _api_payload(version: str) -> bytes:
    return json.dumps(
        {
            "encoding": "base64",
            "content": base64.b64encode(f"{version}\n".encode()).decode(),
        }
    ).encode()


class VersionTests(unittest.TestCase):
    def test_parse_valid_versions(self):
        self.assertEqual(updater.parse_version("2.1.0"), (2, 1, 0))
        self.assertEqual(updater.parse_version("v2.1"), (2, 1))
        self.assertEqual(updater.parse_version(" 3 "), (3,))

    def test_parse_invalid_versions(self):
        for value in ("", "latest", "2.x", "2..1", "-1", "1.0.0-beta", None):
            self.assertIsNone(updater.parse_version(value))

    def test_is_newer(self):
        self.assertTrue(updater.is_newer("2.1.0", "2.0.9"))
        self.assertTrue(updater.is_newer("2.1", "2.0.9"))
        self.assertTrue(updater.is_newer("3", "2.99.99"))
        self.assertFalse(updater.is_newer("2.1.0", "2.1.0"))
        self.assertFalse(updater.is_newer("2.0", "2.0.1"))
        self.assertFalse(updater.is_newer("not-a-version", "2.0.0"))
        self.assertFalse(updater.is_newer("2.0.0", "not-a-version"))


class ManifestTests(unittest.TestCase):
    def test_accepts_comments_and_blank_lines(self):
        text = (
            "# runtime files\n"
            "\n"
            "yoink.py\n"
            "version.txt\n"
            "requirements.txt\n"
            "yoink/__init__.py\n"
        )
        self.assertEqual(
            updater.parse_manifest(text),
            ["yoink.py", "version.txt", "requirements.txt", "yoink/__init__.py"],
        )

    def test_rejects_missing_required_files(self):
        self.assertIsNone(updater.parse_manifest("yoink.py\nversion.txt\n"))

    def test_rejects_absolute_and_escaping_paths(self):
        base = "yoink.py\nversion.txt\nrequirements.txt\n"
        self.assertIsNone(updater.parse_manifest(base + "../evil.py\n"))
        self.assertIsNone(updater.parse_manifest(base + "/etc/passwd\n"))
        self.assertIsNone(updater.parse_manifest(base + "yoink/../../evil.py\n"))


class FetchVersionTests(unittest.TestCase):
    def test_decodes_github_api_payload(self):
        with mock.patch.object(
            updater.urllib.request, "urlopen", return_value=io.BytesIO(_api_payload("2.2.0"))
        ):
            self.assertEqual(updater.fetch_remote_version(), "2.2.0")

    def test_network_error_returns_none(self):
        with mock.patch.object(
            updater.urllib.request,
            "urlopen",
            side_effect=updater.urllib.error.URLError("offline"),
        ):
            self.assertIsNone(updater.fetch_remote_version())

    def test_invalid_payload_returns_none(self):
        payload = json.dumps({"encoding": "base64", "content": "not base64!"}).encode()
        with mock.patch.object(
            updater.urllib.request, "urlopen", return_value=io.BytesIO(payload)
        ):
            self.assertIsNone(updater.fetch_remote_version())

    def test_invalid_version_returns_none(self):
        with mock.patch.object(
            updater.urllib.request, "urlopen", return_value=io.BytesIO(_api_payload("latest"))
        ):
            self.assertIsNone(updater.fetch_remote_version())


class ReplaceFilesTests(unittest.TestCase):
    def test_replaces_existing_and_new_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            staging = root / "staging"
            destination = root / "destination"
            (staging / "yoink").mkdir(parents=True)
            (staging / "yoink.py").write_text("new script", encoding="utf-8")
            (staging / "yoink" / "__init__.py").write_text("new package", encoding="utf-8")
            (staging / "yoink" / "new.py").write_text("new file", encoding="utf-8")
            (destination / "yoink").mkdir(parents=True)
            (destination / "yoink.py").write_text("old script", encoding="utf-8")
            (destination / "yoink" / "__init__.py").write_text(
                "old package", encoding="utf-8"
            )

            console = mock.Mock()
            result = updater._replace_files(
                staging,
                ["yoink.py", "yoink/__init__.py", "yoink/new.py"],
                destination,
                console,
            )

            self.assertTrue(result)
            self.assertEqual(
                (destination / "yoink.py").read_text(encoding="utf-8"), "new script"
            )
            self.assertEqual(
                (destination / "yoink" / "__init__.py").read_text(encoding="utf-8"),
                "new package",
            )
            self.assertEqual(
                (destination / "yoink" / "new.py").read_text(encoding="utf-8"),
                "new file",
            )
            self.assertFalse(console.error.called)


class VersionFileTests(unittest.TestCase):
    def test_version_txt_matches_package(self):
        version_file = Path(__file__).resolve().parents[2] / "version.txt"
        self.assertEqual(version_file.read_text(encoding="utf-8").strip(), __version__)


class MaybeCheckTests(unittest.TestCase):
    def setUp(self):
        self.console = mock.Mock()
        self.config = {
            "last_update_check": None,
            "skipped_update_version": None,
        }
        self._stdin = mock.patch.object(
            updater.sys, "stdin", mock.Mock(isatty=lambda: True)
        )
        self._stdout = mock.patch.object(
            updater.sys, "stdout", mock.Mock(isatty=lambda: True)
        )
        self._stdin.start()
        self._stdout.start()
        self.addCleanup(self._stdin.stop)
        self.addCleanup(self._stdout.stop)

    def test_installs_newer_version_when_confirmed(self):
        self.console.confirm.return_value = True
        with mock.patch.object(
            updater, "fetch_remote_version", return_value=_newer_version()
        ), mock.patch.object(
            updater, "install_update", return_value=True
        ) as install, mock.patch.object(
            updater, "save_config", return_value=True
        ):
            updater.maybe_check_for_update(self.console, self.config)

        install.assert_called_once()
        self.assertIsNotNone(self.config["last_update_check"])

    def test_declining_keeps_running_current_version(self):
        self.console.confirm.return_value = False
        with mock.patch.object(
            updater, "fetch_remote_version", return_value=_newer_version()
        ), mock.patch.object(
            updater, "install_update", return_value=True
        ) as install, mock.patch.object(
            updater, "save_config", return_value=True
        ):
            updater.maybe_check_for_update(self.console, self.config)

        install.assert_not_called()
        self.assertEqual(
            self.config["skipped_update_version"], _newer_version()
        )

    def test_network_error_is_silent(self):
        with mock.patch.object(
            updater, "fetch_remote_version", return_value=None
        ), mock.patch.object(
            updater, "install_update", return_value=True
        ) as install, mock.patch.object(
            updater, "save_config", return_value=True
        ):
            updater.maybe_check_for_update(self.console, self.config)

        install.assert_not_called()
        self.console.confirm.assert_not_called()

    def test_recent_check_is_cached(self):
        self.config["last_update_check"] = time.time()
        with mock.patch.object(updater, "fetch_remote_version") as fetch:
            updater.maybe_check_for_update(self.console, self.config)
        fetch.assert_not_called()

    def test_environment_variable_disables_check(self):
        with mock.patch.dict(os.environ, {"YOINK_NO_UPDATE_CHECK": "1"}):
            with mock.patch.object(updater, "fetch_remote_version") as fetch:
                updater.maybe_check_for_update(self.console, self.config)
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
