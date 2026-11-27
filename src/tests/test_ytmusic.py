import unittest
from unittest import mock

from yoink.models import Track
from yoink.ytmusic import YTMusicSource

EXPECTED = Track(
    title="MONTAGEM STRESS RELIEF - Slowed",
    artist="ToufG, -Prey",
    duration=95,
    source="spotify",
)

GOOD_MATCH = {
    "videoId": "4LTnndpeP2M",
    "title": "MONTAGEM STRESS RELIEF (Slowed)",
    "artists": [{"name": "ToufG"}, {"name": "-Prey"}],
    "duration_seconds": 95,
    "resultType": "song",
}

WRONG_MATCH = {
    "videoId": "Z1pVxjhloXA",
    "title": "MONTAGEM OMEGA (Ultra Slowed)",
    "artists": [{"name": "KLEAVE"}, {"name": "ToufG"}, {"name": "zxroth"}],
    "duration_seconds": 118,
    "resultType": "song",
}

JUNK_MATCH = {
    "videoId": "cRVGxc9vSjI",
    "title": "Stress Relief",
    "artists": [{"name": "late night drive home"}],
    "duration_seconds": 206,
    "resultType": "song",
}


class CleanQueryTests(unittest.TestCase):
    def test_strips_dashes_and_commas(self):
        query = EXPECTED.search_query
        self.assertEqual(
            YTMusicSource._clean_query(query),
            "MONTAGEM STRESS RELIEF Slowed ToufG Prey",
        )

    def test_keeps_accented_letters(self):
        self.assertEqual(
            YTMusicSource._clean_query("MONTAGEM LAÇO (Super Slowed)"),
            "MONTAGEM LAÇO Super Slowed",
        )


class SearchTrackTests(unittest.TestCase):
    def _source(self, side_effects) -> YTMusicSource:
        with mock.patch.object(YTMusicSource, "__init__", lambda self: None):
            source = YTMusicSource()
            source._api = mock.Mock()
            source._api.search.side_effect = side_effects
            # Mock ISRC and yt-dlp fallback to return None (not used in these tests)
            source._search_by_isrc = mock.Mock(return_value=None)
            source._search_ytdlp = mock.Mock(return_value=None)
            return source

    def test_finds_real_match(self):
        source = self._source([[GOOD_MATCH]])
        match = source.search_track(EXPECTED)
        self.assertIsNotNone(match)
        self.assertEqual(match.title, "MONTAGEM STRESS RELIEF (Slowed)")
        self.assertEqual(match.video_id, "4LTnndpeP2M")

    def test_single_wrong_song_is_refused(self):
        source = self._source([[WRONG_MATCH], [WRONG_MATCH]])
        self.assertIsNone(source.search_track(EXPECTED))

    def test_junk_results_are_refused(self):
        source = self._source([[JUNK_MATCH], [WRONG_MATCH]])
        self.assertIsNone(source.search_track(EXPECTED))

    def test_below_threshold_falls_back_to_unfiltered_search(self):
        # songs-only search returns junk; the unfiltered fallback has the match.
        source = self._source([[JUNK_MATCH], [GOOD_MATCH]])
        match = source.search_track(EXPECTED)
        self.assertIsNotNone(match)
        self.assertEqual(match.video_id, "4LTnndpeP2M")


if __name__ == "__main__":
    unittest.main()
