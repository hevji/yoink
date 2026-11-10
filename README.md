# Yoink

A small command-line downloader for **YouTube**, **YouTube Music** and **Spotify**.

- Spotify links are read with [`spotifyscraper`](https://pypi.org/project/spotifyscraper/), matched on YouTube Music with [`ytmusicapi`](https://pypi.org/project/ytmusicapi/), then downloaded as audio with `yt-dlp`.
- YouTube Music albums and playlists are resolved through `ytmusicapi`.
- Regular YouTube links keep working as before.
- Clean progress bars, no yt-dlp log spam, no ASCII banner.

## Install

```powershell
python -m pip install -r requirements.txt
```

ffmpeg is required for MP3 conversion and MP4 merging:
<https://ffmpeg.org/download.html>

If ffmpeg/ffprobe are not installed, Yoink keeps the original audio format
instead of failing, and only downloads pre-merged video streams.

## Usage

```powershell
yoink <url> [options]
```

`yoink.exe` is a small native C++ launcher. It finds `python.exe` on your PATH,
runs `yoink.py` from the same folder, forwards all arguments, and returns the
Python process's exit code. It always uses the live Python code, so editing the
project does not require rebuilding the executable.

You can also run it directly:

```powershell
python yoink.py <url> [options]
```

If Python is not on PATH, set `YOINK_PYTHON` to the full path of `python.exe`.
Set `YOINK_SCRIPT` to use a `yoink.py` stored somewhere else.

### Examples

```powershell
# Video from YouTube
yoink https://youtu.be/dQw4w9WgXcQ

# Audio from YouTube
yoink https://youtu.be/dQw4w9WgXcQ --audio

# A Spotify track (always audio)
yoink https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT

# First 10 tracks of a Spotify playlist
yoink https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M --limit 10

# A YouTube Music playlist or album
yoink https://music.youtube.com/playlist?list=OLAK5uy_...

# A whole YouTube playlist, no confirmation prompt
yoink https://youtube.com/playlist?list=PL... --audio --yes
```

### Options

| Option | Meaning |
| --- | --- |
| `-a`, `--audio` | Download audio only |
| `--video` | Download video even for music-service links |
| `-f`, `--folder PATH` | Save to a different folder for this run |
| `--limit N` | Take at most N tracks from a playlist/album |
| `--no-playlist` | Download only the first item of a playlist |
| `-y`, `--yes` | Skip the playlist confirmation prompt |
| `--quality KBPS` | Audio bitrate: 128, 192, 256 or 320 |
| `--verbose` | Show the yt-dlp output that is normally hidden |
| `--reset` | Forget the saved default download folder |
| `--version` | Print the version |

Exit codes: `0` success, `1` download/setup failure (or partial failure), `2` invalid URL, `130` cancelled.

## Configuration

Settings live in `config.json` next to the project (or wherever `YOINK_CONFIG` points):

```json
{
  "default_folder": "C:\\Users\\you\\Music",
  "audio_format": "mp3",
  "audio_quality": "192",
  "embed_metadata": true,
  "extra_metadata": true,
  "embed_thumbnail": false
}
```

Only `default_folder` is needed; the rest fall back to the defaults above.
`embed_thumbnail: true` downloads cover art and embeds it in audio files.

## Metadata in downloaded files

With ffmpeg installed, `embed_metadata` (on by default) writes yt-dlp's metadata
into every file, where it shows up in the file's **Properties → Details** pane:

- Title, artist/creator, album, album artist, track number, date, genre
- Full video description and source URL
- Publisher (the channel), language, copyright/licence when available
- View and like counts
- Comment: `Downloaded with Yoink - https://github.com/hevji/yoink`

`extra_metadata: false` keeps only the basic tags plus the comment.

Spotify and YouTube Music downloads additionally get the song's resolved
artist, album and track number stamped in, so those files sort correctly in
music players. Cover art can be embedded with `"embed_thumbnail": true`.

## Project layout

```
yoink.py            Entry point used by the launcher and `python yoink.py`
yoink.exe           Native C++ launcher (built from launcher/yoink.cpp)
launcher/yoink.cpp  Finds Python, forwards args, returns the exit code
build.ps1           Compiles yoink.exe
yoink/
  cli.py            Argument parsing and application flow
  downloader.py     yt-dlp wrapper: quiet logs + progress bar
  spotify.py        Spotify metadata via spotifyscraper
  ytmusic.py        YouTube Music metadata/search via ytmusicapi
  console.py        Colours, prompts, spinner, progress bar
  urls.py           URL validation and classification
  config.py         config.json handling
  deps.py           Dependency checks and auto-install
  models.py         Shared Track model
tests/              Unit tests (python -m unittest discover -s tests)
```

## Rebuilding the launcher

`yoink.exe` is compiled from `launcher/yoink.cpp`. It is only about 270 KB and
does not bundle Python or any packages.

```powershell
.\build.ps1
```

The build script finds `g++` or `clang++` on PATH, or a WinGet WinLibs install.
To build with a specific compiler, set `YOINK_CXX` to its full path. Install a
compiler with:

```powershell
winget install BrechtSanders.WinLibs.POSIX.UCRT
```
