#!/bin/sh
# Install or update Yoink for Linux and macOS.
#
# Environment overrides:
#   YOINK_HOME       install directory (default: $XDG_DATA_HOME/yoink)
#   YOINK_BIN        directory for the yoink launcher (default: ~/.local/bin)
#   YOINK_PYTHON     Python 3 executable (default: python3)
#   YOINK_REPO       GitHub repository (default: hevji/yoink)
#   YOINK_BRANCH     branch to install (default: main)
#   YOINK_BASE_URL   raw file base URL (useful for mirrors and testing)
#   YOINK_SKIP_DEPS  set to skip pip install (advanced/testing only)
set -eu

REPO="${YOINK_REPO:-hevji/yoink}"
BRANCH="${YOINK_BRANCH:-main}"
BASE_URL="${YOINK_BASE_URL:-https://raw.githubusercontent.com/$REPO/$BRANCH}"
INSTALL_DIR="${YOINK_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/yoink}"
BIN_DIR="${YOINK_BIN:-$HOME/.local/bin}"
PYTHON="${YOINK_PYTHON:-python3}"

TERMUX=0
case "${PREFIX:-}" in
    *com.termux*) TERMUX=1 ;;
esac
[ -n "${TERMUX_VERSION:-}" ] && TERMUX=1

fail() {
    echo "yoink: $*" >&2
    exit 1
}

command -v "$PYTHON" >/dev/null 2>&1 ||
    fail "Python 3 was not found. Install Python 3.10 or newer and try again."

if ! "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    fail "Yoink requires Python 3.10 or newer ($PYTHON is too old)."
fi

if command -v curl >/dev/null 2>&1; then
    download() {
        curl -fsSL --retry 3 --connect-timeout 10 -o "$2.part" "$1" &&
            mv -f "$2.part" "$2"
    }
elif command -v wget >/dev/null 2>&1; then
    download() {
        wget -q -O "$2.part" "$1" &&
            mv -f "$2.part" "$2"
    }
else
    fail "curl or wget is required to download Yoink."
fi

download_file() {
    download "$1" "$2" || fail "Could not download $1"
    [ -s "$2" ] || fail "Downloaded file is empty: $1"
}

staging=$(mktemp -d "${TMPDIR:-/tmp}/yoink-install.XXXXXX")
trap 'rm -rf "$staging"' EXIT INT TERM

echo "Downloading Yoink..."
download_file "$BASE_URL/manifest.txt" "$staging/manifest.txt"

while IFS= read -r entry || [ -n "$entry" ]; do
    entry=$(printf '%s' "$entry" | tr -d '\r')
    [ -n "$entry" ] || continue
    case "$entry" in
        \#*) continue ;;
        /*|*..*) fail "Invalid path in manifest: $entry" ;;
    esac
    mkdir -p "$staging/$(dirname "$entry")"
    download_file "$BASE_URL/$entry" "$staging/$entry"
done < "$staging/manifest.txt"

for required in yoink.py version.txt requirements.txt; do
    [ -s "$staging/$required" ] || fail "Manifest did not provide $required."
done

"$PYTHON" - "$staging" <<'PY' || fail "The downloaded Python files are invalid."
import pathlib
import py_compile
import sys

root = pathlib.Path(sys.argv[1])
for path in root.rglob("*.py"):
    py_compile.compile(str(path), doraise=True)
PY

"$PYTHON" - "$staging/version.txt" <<'PY' || fail "The downloaded version.txt is invalid."
import re
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    value = handle.read().strip()
if not re.fullmatch(r"\d+(?:\.\d+)*", value):
    raise SystemExit(1)
PY

echo "Installing into $INSTALL_DIR..."
mkdir -p "$INSTALL_DIR"

if [ ! -x "$INSTALL_DIR/.venv/bin/python" ]; then
    echo "Creating virtual environment..."
    if [ "$TERMUX" -eq 1 ]; then
        "$PYTHON" -m venv "$INSTALL_DIR/.venv" ||
            fail "Could not create a virtual environment. Try: pkg install python"
    else
        "$PYTHON" -m venv "$INSTALL_DIR/.venv" ||
            fail "Could not create a virtual environment. On Debian/Ubuntu install python3-venv."
    fi
fi
VENV_PYTHON="$INSTALL_DIR/.venv/bin/python"

if [ -z "${YOINK_SKIP_DEPS:-}" ]; then
    echo "Installing dependencies..."
    "$VENV_PYTHON" -m pip install --quiet --disable-pip-version-check \
        -r "$staging/requirements.txt" ||
        fail "Could not install the Python dependencies."
fi

while IFS= read -r entry || [ -n "$entry" ]; do
    entry=$(printf '%s' "$entry" | tr -d '\r')
    [ -n "$entry" ] || continue
    case "$entry" in
        \#*) continue ;;
    esac
    target="$INSTALL_DIR/$entry"
    mkdir -p "$(dirname "$target")"
    cp "$staging/$entry" "$target.yoink-new"
    mv -f "$target.yoink-new" "$target"
done < "$staging/manifest.txt"

mkdir -p "$BIN_DIR"
launcher="$BIN_DIR/yoink"
cat > "$launcher" <<EOF
#!/bin/sh
exec "$VENV_PYTHON" "$INSTALL_DIR/yoink.py" "\$@"
EOF
chmod +x "$launcher"

echo
echo "Yoink is installed."
echo "  Command: $launcher"
echo "  Files:   $INSTALL_DIR"

case ":${PATH:-}:" in
    *":$BIN_DIR:"*) ;;
    *)
        echo
        echo "Add $BIN_DIR to your PATH to run 'yoink' from any directory:"
        echo "  export PATH=\"$BIN_DIR:\$PATH\""
        ;;
esac

if [ "$TERMUX" -eq 1 ]; then
    echo
    echo "Android/Termux notes:"
    if ! command -v ffmpeg >/dev/null 2>&1; then
        echo "  Install ffmpeg:       pkg install ffmpeg"
    fi
    if [ ! -d "$HOME/storage/shared" ]; then
        echo "  Grant storage access: termux-setup-storage"
    else
        echo "  Music defaults to:    $HOME/storage/shared/Music"
    fi
fi
