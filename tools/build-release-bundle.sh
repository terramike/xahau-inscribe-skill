#!/usr/bin/env bash
# Build the xahau-inscribe release bundle from the tracked file list.
#
# HAZARD GUARD: the archive is built ONLY from `git ls-files` output, so
# untracked files — above all a PREVIOUS bundle sitting in release/ —
# can never be swept into the new archive (the recursive self-archive
# bug that bit the XRPL edition's first bundle build). release/ is
# gitignored, so the output file itself is untracked by construction.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

VERSION="$(python3 -c "import json; print(json.load(open('manifest.json'))['version'])")"
OUT="release/xahau-inscribe-${VERSION}.tar.gz"
mkdir -p release

LIST="$(mktemp)"
trap 'rm -f "$LIST"' EXIT

# Tracked files only; drop anything that must never ship in the bundle.
git ls-files \
  | grep -v -e '^release/' \
            -e 'wallet.*\.json$' \
            -e '\.seed$' \
            -e '\.bin$' \
            -e '__pycache__' \
  > "$LIST"

echo "bundling $(wc -l < "$LIST") files -> $OUT"
tar -czf "$OUT" -T "$LIST"

# Self-check: the archive must not contain itself or any release/ path.
if tar -tzf "$OUT" | grep -q '^release/'; then
  echo "FATAL: bundle contains release/ entries — refusing" >&2
  exit 1
fi

sha256sum "$OUT"
wc -c "$OUT"
