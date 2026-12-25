#!/usr/bin/env bash
# One command: a fresh virtual environment with the released Encompute wheel,
# the release's command-line tool unpacked inside this project (both checked
# against the release's SHA256SUMS), then the demo.
#
#   ./run.sh                              # macOS arm64 or Linux x86_64
#   ENCOMPUTE_VERSION=<version> ./run.sh  # a later 0.3.x release, same Python API and CLI
#   PYTHON=/path/to/python3.12 ./run.sh   # choose the interpreter (3.11 or later)
#
# Network use: SHA256SUMS, the wheel and the CLI archive from the GitHub
# release, nothing else. The wheel has no required dependencies, so pip
# installs it with --no-index and never contacts PyPI. The demo's
# coordinator and hospital processes talk to each other on 127.0.0.1 only.
set -euo pipefail
START=$(date +%s)
VERSION="${ENCOMPUTE_VERSION:-0.3.6}"
RELEASE="https://github.com/BAder82t/Encompute/releases/download/v${VERSION}"
HERE="$(cd "$(dirname "$0")" && pwd)"
CACHE="$HERE/.cache/$VERSION"
VENV="$HERE/.venv"

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) PLATFORM='macosx_[0-9_]+_arm64'; CLI_PLATFORM='macos-arm64' ;;
  Linux-x86_64) PLATFORM='manylinux_[0-9_]+_x86_64'; CLI_PLATFORM='linux-x86_64' ;;
  *) echo "No release wheel for $(uname -s) $(uname -m) (macOS arm64 and Linux x86_64 only)" >&2; exit 1 ;;
esac

# Python 3.11 or later (the release's CI tests 3.11 and 3.12).
PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for c in python3.12 python3.11 python3.13 python3; do
    if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
      PY="$c"; break
    fi
  done
fi
[ -n "$PY" ] || { echo "Python 3.11 or later is required" >&2; exit 1; }

echo "== Setup: Encompute $VERSION release wheel and CLI, fresh virtual environment =="
mkdir -p "$CACHE"
curl -fsSL --proto '=https' -o "$CACHE/SHA256SUMS" "$RELEASE/SHA256SUMS"

# listed REGEX: the one release asset whose name in SHA256SUMS matches.
listed() {
  awk '{sub(/^\*/, "", $2); print $2}' "$CACHE/SHA256SUMS" | grep -E "^$1\$" | head -n 1 || true
}

# sha256 FILE: sha256sum on Linux, shasum on macOS.
sha256() {
  if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | awk '{print $1}'
}

# fetch NAME: download a release asset (unless cached) and refuse it unless
# its SHA-256 is the one the release's SHA256SUMS lists.
fetch() {
  local name="$1" expected actual
  expected="$(awk -v f="$name" '{n = $2; sub(/^\*/, "", n)} n == f {print $1}' "$CACHE/SHA256SUMS")"
  [ -f "$CACHE/$name" ] || curl -fsSL --proto '=https' -o "$CACHE/$name" "$RELEASE/$name"
  actual="$(sha256 "$CACHE/$name")"
  if [ -z "$expected" ] || [ "$expected" != "$actual" ]; then
    echo "CHECKSUM MISMATCH for $name (expected $expected, got $actual); nothing installed" >&2
    rm -f "$CACHE/$name"
    exit 1
  fi
  printf '%-9s %s\nSHA-256   %s  (matches the release'"'"'s SHA256SUMS)\n' "$2" "$name" "$actual"
}

V="${VERSION//./\\.}"
WHEEL="$(listed "encompute-${V}-cp3[0-9]+-abi3-${PLATFORM}\.whl")"
[ -n "$WHEEL" ] || { echo "SHA256SUMS for $VERSION lists no wheel for this platform" >&2; exit 1; }
CLI_ARCHIVE="$(listed "encompute-${V}-${CLI_PLATFORM}\.tar\.gz")"
[ -n "$CLI_ARCHIVE" ] || { echo "SHA256SUMS for $VERSION lists no CLI archive for this platform" >&2; exit 1; }
fetch "$WHEEL" Wheel
fetch "$CLI_ARCHIVE" Archive

# Unpack the CLI archive inside the project, refusing absolute or ../ paths.
CLI_DIR="$CACHE/cli"
rm -rf "$CLI_DIR"
mkdir -p "$CLI_DIR"
if tar -tzf "$CACHE/$CLI_ARCHIVE" | grep -Eq '^/|(^|/)\.\.(/|$)'; then
  echo "$CLI_ARCHIVE has an absolute or ../ path; not unpacked" >&2
  exit 1
fi
tar -xzf "$CACHE/$CLI_ARCHIVE" -C "$CLI_DIR"
CLI="$(find "$CLI_DIR" -type f -name encompute -perm -u+x | head -n 1)"
[ -n "$CLI" ] || { echo "$CLI_ARCHIVE holds no encompute executable" >&2; exit 1; }
echo "CLI       ${CLI#"$HERE/"} ($("$CLI" --version 2>&1 | head -n 1))"

rm -rf "$VENV"
"$PY" -m venv "$VENV"
PIP_DISABLE_PIP_VERSION_CHECK=1 "$VENV/bin/python" -m pip install --quiet --no-index --no-deps "$CACHE/$WHEEL"
"$VENV/bin/python" -I -c '
import sys, encompute
assert encompute.__file__.startswith(sys.prefix), "encompute is not the one installed in this venv"
print("Python   ", sys.version.split()[0], "in the fresh .venv")
print("Encompute", encompute.__version__, "installed from the release wheel into that .venv")
'

"$VENV/bin/python" -I "$HERE/demo/demo.py" --version "$VERSION" --cli "$CLI"
echo
echo "Elapsed from the start of run.sh to the summary: $(( $(date +%s) - START )) s"
