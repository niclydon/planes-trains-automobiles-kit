#!/bin/sh
# refresh_faa_registry.sh - refresh the local FAA registry index.
#
# Downloads the FAA's releasable aircraft database, validates
# the zip before trusting it, and rebuilds data/faa_index.db
# (or the directory given as $1) with flights/build_faa_index.py.
# The registry changes slowly; weekly is plenty (cron it if you
# like). On any failure the previous index stays in place: the
# builder writes via a temp file and replaces atomically.
#
# Two gotchas, both learned the hard way:
#   - registry.faa.gov's CDN rejects the default curl user
#     agent, so present a browser UA. Without it the download
#     "succeeds" with an error page instead of a zip.
#   - Never unzip the whole release into the data directory:
#     only MASTER.txt and ACFTREF.txt are needed, and they are
#     extracted into a scratch dir that is removed afterwards.
#
# Usage: scripts/refresh_faa_registry.sh [data-dir]
set -eu
DATA_DIR="${1:-data}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UA='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
URL='https://registry.faa.gov/database/ReleasableAircraft.zip'
SCRATCH="$(mktemp -d)"
trap 'rm -rf "$SCRATCH"' EXIT

echo "[$(date -Is)] FAA registry refresh start"
curl -sL -A "$UA" -o "$SCRATCH/ReleasableAircraft.zip" "$URL"
if ! unzip -t -q "$SCRATCH/ReleasableAircraft.zip" >/dev/null 2>&1; then
    echo "downloaded file is not a valid zip; keeping old index" >&2
    exit 1
fi
unzip -o -q "$SCRATCH/ReleasableAircraft.zip" MASTER.txt ACFTREF.txt \
    -d "$SCRATCH"
mkdir -p "$DATA_DIR"
PYTHONPATH="$ROOT/src" python3 -m flights.build_faa_index \
    --master "$SCRATCH/MASTER.txt" --acftref "$SCRATCH/ACFTREF.txt" \
    --out "$DATA_DIR/faa_index.db"
echo "[$(date -Is)] FAA registry refresh ok"
