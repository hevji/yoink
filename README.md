# Yoink

A small command-line downloader for **YouTube**, **YouTube Music** and **Spotify**.

- Spotify links are read with [`spotifyscraper`](https://pypi.org/project/spotifyscraper/), matched on YouTube Music with [`ytmusicapi`](https://pypi.org/project/ytmusicapi/), then downloaded as audio with `yt-dlp`.
- YouTube Music albums and playlists are resolved through `ytmusicapi`.
- Regular YouTube links keep working as before.
- Warns when a VPN or Cloudflare WARP is active, since YouTube Music often
  blocks or throttles VPN traffic.
- Clean progress bars, no yt-dlp log spam, no ASCII banner.
- Runs on Windows, Linux, macOS and Android (Termux).

## Requirements

- Python 3.10 or newer.
- `ffmpeg` and `ffprobe` for MP3 conversion and MP4 merging.
  Without them, Yoink keeps the original audio format and only downloads
  pre-merged video streams.
- An internet connection for downloads and metadata lookups.

Video downloads prefer H.264/AVC1 MP4 streams so the result plays in common
players (AV1 streams can show up as a black screen).

ffmpeg:

- Windows: <https://ffmpeg.org/download.html>
- macOS: `brew install ffmpeg`
- Debian/Ubuntu: `sudo apt install ffmpeg`
- Fedora: `sudo dnf install ffmpeg`
- Android/Termux: `pkg install ffmpeg`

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

### Android (Termux)

Install the prerequisites and grant storage access once:

```sh
pkg update
pkg install python ffmpeg termux-tools
termux-setup-storage
```

Then run the same installer as on Linux:

```sh
chmod +x install.sh
./install.sh
```

On Termux, Yoink uses Android's shared storage so downloads show up in the
Music app, gallery and file managers:

- Audio downloads default to `~/storage/shared/Music` (`/storage/emulated/0/Music`).
- Video downloads default to `~/storage/shared/Movies`.
- The folder menu also offers `~/storage/shared/Download` and a private Yoink
  folder under `~/.local/share/yoink/Downloads`.

After downloading, Yoink asks Android's media scanner to index new files so they
appear in the Music app right away.

If `termux-setup-storage` was not run or storage permission was refused, Yoink
falls back to Termux's private storage and offers to open a local browser link
(`--browser` forces it). The browser downloads the files itself, so they land
in Android's Downloads folder where other apps can see them. You can also run
`termux-setup-storage` and choose the shared Music folder next time.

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

# Android/Termux: force a local browser download link
yoink https://youtu.be/dQw4w9WgXcQ --audio --browser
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
| `--cover` / `--no-cover` | Embed cover art (default: on, from config) |
| `--sponsorblock CATS` | SponsorBlock categories to remove |
| `--parallel N` | Concurrent playlist downloads (max 4) |
| `--verbose` | Show the yt-dlp output that is normally hidden |
| `--no-update-check` | Skip the automatic update check |
| `--browser` | Serve downloads over a local link and open the browser (Android/Termux fallback) |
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
  "embed_thumbnail": true
}
```

Only `default_folder` is needed; the rest fall back to the defaults above.
`embed_thumbnail` (on by default) downloads cover art and embeds it in the
downloaded file; use `--no-cover` or set it to `false` to opt out.
On Termux, point `default_folder` at shared storage (for example
`~/storage/shared/Music`) so Android apps can see the downloads.

## Metadata in downloaded files

With ffmpeg installed, `embed_metadata` (on by default) writes yt-dlp's metadata
into every file, where music players and file managers can read it:

- Title, artist/creator, album, album artist, track number, date, genre
- Cover art (embedded thumbnail, on by default)
- Full video description and source URL
- Publisher (the channel), language, copyright/licence when available
- View and like counts
- Comment: `Downloaded with Yoink - https://github.com/hevji/yoink`

`extra_metadata: false` keeps only the basic tags plus the comment.

Spotify and YouTube Music downloads additionally get the song's resolved
artist, album and track number stamped in, so those files sort correctly in
music players. Cover art is embedded by default; disable it with `--no-cover`
or `"embed_thumbnail": false`.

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
  android.py          Android/Termux storage, media scan and browser link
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

## Latest release: 2.3.0

- Added Android/Termux support: defaults to the shared Music and Movies
  folders, scans new files into Android's media library, and detects missing
  storage permission.
- Added `--browser`: serves downloads over a short-lived local link and opens
  the browser, so files can be saved into Android's Downloads folder when
  Termux cannot write to shared storage.
- Added Termux install hints (`pkg install ffmpeg`, `termux-setup-storage`).

### 2.2.0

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
