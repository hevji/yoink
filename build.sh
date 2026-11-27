#!/bin/sh
# Build the native yoink launcher (runs yoink.py with Python).
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
source_file="$root/src/launcher/yoink.cpp"
output="$root/bin/yoink"
temporary="$output.new"

find_compiler() {
    if [ -n "${YOINK_CXX:-}" ]; then
        printf '%s\n' "$YOINK_CXX"
        return 0
    fi

    for candidate in c++ g++ clang++; do
        if command -v "$candidate" >/dev/null 2>&1; then
            command -v "$candidate"
            return 0
        fi
    done

    return 1
}

compiler=$(find_compiler) || {
    echo "No C++ compiler found. Install g++ or clang++, or set YOINK_CXX." >&2
    exit 1
}

echo "Using compiler: $compiler"
mkdir -p "$root/bin"

if ! "$compiler" -std=c++17 -O2 -s "$source_file" -o "$temporary"; then
    rm -f "$temporary"
    echo "Compilation failed." >&2
    exit 1
fi

mv -f "$temporary" "$output"
chmod +x "$output"
echo "Built $output"
