import unittest
from unittest import mock

from yoink import cli


class CoverOptionTests(unittest.TestCase):
    def test_cover_options_are_mutually_exclusive(self):
        parser = cli._build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["https://youtu.be/x", "--cover", "--no-cover"])

    def test_parser_defaults_cover_to_none(self):
        parser = cli._build_parser()
        args = parser.parse_args(["https://youtu.be/x"])
        self.assertIsNone(args.embed_thumbnail)

    def _run_with_args(self, *extra):
        seen = {}

        def capture_config(_console, config):
            seen.update(config)

        with mock.patch.object(cli, "load_config", return_value={"embed_thumbnail": True}), \
                mock.patch.object(cli, "maybe_check_for_update", side_effect=capture_config), \
                mock.patch.object(cli, "ensure_yt_dlp", return_value=False):
            code = cli._run(["https://youtu.be/dQw4w9WgXcQ", *extra])
        return code, seen

    def test_no_cover_disables_thumbnail_embedding(self):
        code, config = self._run_with_args("--no-cover")
        self.assertEqual(code, 1)
        self.assertFalse(config["embed_thumbnail"])

    def test_cover_enables_thumbnail_embedding(self):
        with mock.patch.object(cli, "load_config", return_value={"embed_thumbnail": False}):
            code, config = self._run_with_args("--cover")
        self.assertEqual(code, 1)
        self.assertTrue(config["embed_thumbnail"])


if __name__ == "__main__":
    unittest.main()
