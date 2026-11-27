# Yoink

A small command-line downloader for **YouTube**, **YouTube Music** and **Spotify**.

- Spotify links are read with [`spotifyscraper`](https://pypi.org/project/spotifyscraper/), matched on YouTube Music with [`ytmusicapi`](https://pypi.org/project/ytmusicapi/), then downloaded as audio with `yt-dlp`.
- YouTube Music albums and playlists are resolved through `ytmusicapi`.
- Regular YouTube links keep working as before.
- Warns when a VPN or Cloudflare WARP is active, since YouTube Music often
  blocks or throttles VPN traffic.
- Clean progress bars, no yt-dlp log spam, no ASCII banner.
- Runs on Windows, Linux and macOS.

## Requirements

- Python 3.10 or newer.
- `ffmpeg` and `ffprobe` for MP3 conversion and MP4 merging.
  Without them, Yoink keeps the original audio format and only downloads
  pre-merged video streams.
- An internet connection for downloads and metadata lookups.

ffmpeg:

- Windows: <https://ffmpeg.org/download.html>
- macOS: `brew install ffmpeg`
- Debian/Ubuntu: `sudo apt install ffmpeg`
- Fedora: `sudo dnf install ffmpeg`

## Install

### Windows

Run `install.bat` from the project folder:

```bat
install.bat
```

The installer downloads the runtime files from the repository, creates a private
virtual environment in `%LOCALAPPDATA%\Yoink`, installs the Python dependencies,
and creates `%LOCALAPPDATA%\Yoink\yoink.bat`. It also adds that folder to your
user `PATH`, so `yoink` works from a new terminal.

### Linux and macOS

Run `install.sh`:

```sh
chmod +x install.sh
./install.sh
```

The installer downloads the runtime files, creates a virtual environment in
`${XDG_DATA_HOME:-$HOME/.local/share}/yoink`, installs the dependencies, and
writes the `yoink` launcher to `~/.local/bin`.

### Manual install

```sh
python3 -m pip install -r requirements.txt
python3 yoink.py <url>
```

You can also install Yoink as a normal Python command:

```sh
python3 -m pip install .
```

Or with [pipx](https://pipx.pypa.io/):

```sh
pipx install .
```

## Usage

```sh
yoink <url> [options]
```

If you installed manually, use `python3 yoink.py <url> [options]` or
`python3 -m yoink <url> [options]` instead.

### Examples

```sh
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
| `--sponsorblock CATS` | SponsorBlock categories to remove |
| `--parallel N` | Concurrent playlist downloads (max 4) |
| `--verbose` | Show the yt-dlp output that is normally hidden |
| `--no-update-check` | Skip the automatic update check |
| `--reset` | Forget the saved default download folder |
| `--version` | Print the version |

Exit codes: `0` success, `1` download/setup failure (or partial failure), `2`
invalid URL, `130` cancelled.

## Updating

Yoink checks `version.txt` in the repository through the GitHub API at most once
per day. When a newer version is available it shows a `Y/n` prompt:

```text
  Update available
  • Installed: 2.0.0    Latest: 2.1.0
  Update to 2.1.0? [Y/n]
```

If you accept, the updated scripts are downloaded, validated, and installed
in place. If you decline, the current version keeps running normally.

The check is skipped when stdin or stdout is not a terminal, when
`YOINK_NO_UPDATE_CHECK` is set, or when `--no-update-check` is passed. Updates
are staged in a temporary directory and the Python files are syntax-checked
before anything is replaced, so a failed download cannot leave a half-written
installation.

## Configuration

Settings live in `config.json` next to the project (or wherever `YOINK_CONFIG`
points):

```json
{
  "default_folder": "~/Music",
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
into every file, where music players and file managers can read it:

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
yoink.py              Entry point used by the launcher and `python yoink.py`
version.txt           Current version, read by the updater
manifest.txt          Runtime files downloaded by the installers and updater
requirements.txt      Python dependencies
install.bat           Windows installer
install.sh            Linux/macOS installer
build.ps1             Builds the Windows launcher (bin/yoink.exe)
build.sh              Builds the Linux/macOS launcher (bin/yoink)
src/launcher/yoink.cpp  Native launcher source
src/tests/            Unit tests
yoink/
  cli.py              Argument parsing and application flow
  updater.py          Version check, download validation and safe replacement
  downloader.py       yt-dlp wrapper: quiet logs + progress bar
  spotify.py          Spotify metadata via spotifyscraper
  ytmusic.py          YouTube Music metadata/search via ytmusicapi
  console.py          Colours, prompts, spinner, progress bar
  urls.py             URL validation and classification
  vpn.py              VPN / Cloudflare WARP detection
  config.py           config.json handling
  deps.py             Dependency checks and auto-install
  models.py           Shared Track model
```

Compiled launchers and `yoink.exe` are not tracked in Git.

## Development

Run the tests from the project root:

```sh
python -m unittest discover -s src/tests
```

Build the native launcher:

```powershell
# Windows
.\build.ps1
```

```sh
# Linux / macOS
./build.sh
```

The Windows build uses `g++`, `clang++`, or a WinGet WinLibs install. The POSIX
build uses `c++`, `g++`, or `clang++`. Set `YOINK_CXX` to choose a compiler.

## Latest release: 2.2.0

- Warns when a VPN or Cloudflare WARP is active, since YouTube Music often
  blocks or throttles VPN traffic.

### 2.1.0

- Added Linux and macOS support, including a portable native launcher.
- Added `install.bat` and `install.sh`, which download the runtime files,
  create a private virtual environment, install dependencies, and set up a
  per-user `yoink` command.
- Added a built-in updater that checks `version.txt` through the GitHub API,
  prompts with `Y/n`, validates every downloaded file, and rolls back failed
  replacements.
- Moved the launcher and tests into `src/` and updated build and test paths.
- Removed the tracked `yoink.exe`; compiled launchers are now generated locally.
- Improved cross-platform behaviour: POSIX-safe filenames, ANSI colour detection,
  macOS `Movies` folder, and platform-specific ffmpeg hints.
