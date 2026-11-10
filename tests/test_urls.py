import unittest

from yoink.urls import Source, classify, looks_like_url


class ClassifyTests(unittest.TestCase):
    def test_youtu_be(self):
        info = classify("https://youtu.be/dQw4w9WgXcQ")
        self.assertEqual(info.source, Source.YOUTUBE)
        self.assertEqual(info.kind, "video")
        self.assertEqual(info.entity_id, "dQw4w9WgXcQ")

    def test_youtube_watch_playlist(self):
        info = classify("https://www.youtube.com/watch?v=abc&list=PL123")
        self.assertEqual(info.source, Source.YOUTUBE)
        self.assertEqual(info.kind, "playlist")
        self.assertTrue(info.is_playlist)
        self.assertEqual(info.entity_id, "PL123")

    def test_youtube_playlist_page(self):
        info = classify("https://youtube.com/playlist?list=PL999")
        self.assertTrue(info.is_playlist)
        self.assertEqual(info.entity_id, "PL999")

    def test_youtube_music_playlist(self):
        info = classify("https://music.youtube.com/playlist?list=OLAK5uy_abc")
        self.assertEqual(info.source, Source.YOUTUBE_MUSIC)
        self.assertEqual(info.kind, "playlist")
        self.assertTrue(info.is_playlist)

    def test_youtube_music_album(self):
        info = classify("https://music.youtube.com/browse/MPREb_abc")
        self.assertEqual(info.source, Source.YOUTUBE_MUSIC)
        self.assertEqual(info.kind, "album")
        self.assertEqual(info.entity_id, "MPREb_abc")

    def test_youtube_music_radio_is_video(self):
        info = classify("https://music.youtube.com/watch?v=abc&list=RDAMVMabc")
        self.assertEqual(info.kind, "video")
        self.assertEqual(info.entity_id, "abc")

    def test_youtube_music_watch_with_playlist(self):
        info = classify("https://music.youtube.com/watch?v=abc&list=PLxyz")
        self.assertEqual(info.kind, "playlist")
        self.assertTrue(info.is_playlist)

    def test_spotify_track(self):
        info = classify("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT")
        self.assertEqual(info.source, Source.SPOTIFY)
        self.assertEqual(info.kind, "track")
        self.assertEqual(info.entity_id, "4cOdK2wGLETKBW3PvgPWqT")
        self.assertFalse(info.is_playlist)

    def test_spotify_playlist_with_intl_prefix(self):
        info = classify(
            "https://open.spotify.com/intl-de/playlist/37i9dQZF1DXcBWIGoYBM5M"
        )
        self.assertEqual(info.source, Source.SPOTIFY)
        self.assertEqual(info.kind, "playlist")
        self.assertTrue(info.is_playlist)

    def test_spotify_uri(self):
        info = classify("spotify:album:abc123")
        self.assertEqual(info.source, Source.SPOTIFY)
        self.assertEqual(info.kind, "album")
        self.assertEqual(info.entity_id, "abc123")

    def test_generic_site(self):
        info = classify("https://vimeo.com/12345")
        self.assertEqual(info.source, Source.GENERIC)
        self.assertEqual(info.kind, "other")

    def test_scheme_is_added(self):
        info = classify("youtu.be/dQw4w9WgXcQ")
        self.assertEqual(info.source, Source.YOUTUBE)


class ValidationTests(unittest.TestCase):
    def test_accepts_urls(self):
        self.assertTrue(looks_like_url("https://youtu.be/abc"))
        self.assertTrue(looks_like_url("youtube.com/watch?v=abc"))
        self.assertTrue(looks_like_url("spotify:track:abc"))

    def test_rejects_junk(self):
        self.assertFalse(looks_like_url("not a url"))
        self.assertFalse(looks_like_url("hello"))


if __name__ == "__main__":
    unittest.main()
