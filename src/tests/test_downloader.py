import unittest
from pathlib import Path
from unittest import mock

import yoink.downloader as downloader
from yoink.downloader import REPO_URL, Downloader, _YTDLPOptionsBuilder


def _metadata_pp_keys(options) -> set[str]:
    return {pp["key"] for pp in options.get("postprocessors", [])}


class OptionsMetadataTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(downloader.shutil, "which", return_value="C:/ffmpeg.exe")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _build_options(self, config: dict | None = None, tags: dict | None = None) -> dict:
        logger = downloader._QuietLogger()
        ui = downloader._DownloadUI(mock.Mock())
        builder = _YTDLPOptionsBuilder(config or {}, logger, ui, Path("."))
        return builder.build(audio=True, noplaylist=True, tags=tags)

    def _tag_names(self, options) -> list[str]:
        return [
            action[2]
            for pp in options["postprocessors"]
            if pp["key"] == "MetadataParser"
            for action in pp["actions"]
        ]

    def test_comment_tag_is_added_by_default(self):
        options = self._build_options()
        names = self._tag_names(options)
        self.assertIn("meta_comment", names)
        comment_action = next(
            action
            for pp in options["postprocessors"]
            if pp["key"] == "MetadataParser"
            for action in pp["actions"]
            if action[2] == "meta_comment"
        )
        self.assertEqual(
            comment_action[1],
            "Yoink: github.com/hevji/yoink",
        )
        self.assertIn(
            {"key": "FFmpegMetadata", "add_metadata": True},
            options["postprocessors"],
        )

    def test_extra_metadata_tags_added_by_default(self):
        options = self._build_options()
        names = self._tag_names(options)
        self.assertIn("meta_publisher", names)
        self.assertIn("meta_views", names)
        self.assertIn("meta_likes", names)
        self.assertIn("meta_language", names)

    def test_extra_metadata_can_be_disabled(self):
        options = self._build_options({"extra_metadata": False})
        names = self._tag_names(options)
        self.assertNotIn("meta_views", names)
        self.assertIn("meta_comment", names)

    def test_embed_metadata_disabled_removes_all_tags(self):
        options = self._build_options({"embed_metadata": False})
        keys = _metadata_pp_keys(options)
        self.assertNotIn("FFmpegMetadata", keys)
        self.assertNotIn("MetadataParser", keys)

    def test_track_tags_are_escaped_and_passed_through(self):
        options = self._build_options(tags={"artist": "AC/DC 50%", "album": "Back in Black"})
        actions = {
            action[2]: action[1]
            for pp in options["postprocessors"]
            if pp["key"] == "MetadataParser"
            for action in pp["actions"]
        }
        self.assertEqual(actions["meta_artist"], "AC/DC 50%%")
        self.assertEqual(actions["meta_album"], "Back in Black")

    def test_empty_tags_are_skipped(self):
        options = self._build_options(tags={"artist": "", "album": None, "track": "2"})
        names = self._tag_names(options)
        self.assertNotIn("meta_artist", names)
        self.assertNotIn("meta_album", names)
        self.assertIn("meta_track", names)

    def test_cover_art_is_embedded_by_default(self):
        options = self._build_options()
        self.assertTrue(options.get("writethumbnail"))
        self.assertIn("EmbedThumbnail", _metadata_pp_keys(options))

    def test_cover_art_can_be_disabled(self):
        options = self._build_options({"embed_thumbnail": False})
        self.assertNotIn("writethumbnail", options)
        self.assertNotIn("EmbedThumbnail", _metadata_pp_keys(options))

    def test_cover_art_is_embedded_for_video_too(self):
        logger = downloader._QuietLogger()
        ui = downloader._DownloadUI(mock.Mock())
        builder = _YTDLPOptionsBuilder({}, logger, ui, Path("."))
        options = builder.build(audio=False, noplaylist=True, tags=None)
        self.assertTrue(options.get("writethumbnail"))
        self.assertIn("EmbedThumbnail", _metadata_pp_keys(options))

    def test_video_format_prefers_h264_over_av1(self):
        logger = downloader._QuietLogger()
        ui = downloader._DownloadUI(mock.Mock())
        builder = _YTDLPOptionsBuilder({}, logger, ui, Path("."))
        options = builder.build(audio=False, noplaylist=True, tags=None)
        selector = options["format"]
        self.assertLess(selector.index("vcodec^=avc1"), selector.index("bestvideo[ext=mp4]+"))

    def test_large_downloads_use_chunked_http_and_more_retries(self):
        options = self._build_options()
        self.assertGreater(options["retries"], 5)
        self.assertGreater(options["http_chunk_size"], 0)

    def test_no_ffmpeg_means_no_tags(self):
        with mock.patch.object(downloader.shutil, "which", return_value=None):
            options = self._build_options(tags={"artist": "Someone"})
        self.assertNotIn("postprocessors", options)
        # Falls back to keeping the original audio stream.
        self.assertEqual(options["format"], "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio")


if __name__ == "__main__":
    unittest.main()