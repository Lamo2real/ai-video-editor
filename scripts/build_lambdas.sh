#!/usr/bin/env bash
# Builds build/api.zip (tiny, no deps) and build/worker.zip (anthropic + ffmpeg) for Linux x86_64 Lambda.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/build"
rm -rf "$OUT" && mkdir -p "$OUT/api" "$OUT/worker"

cp -r "$ROOT/backend/src/cutline" "$OUT/api/"
(cd "$OUT/api" && zip -qr "$OUT/api.zip" .)

python3 -m pip install --quiet --target "$OUT/worker" \
  --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 --only-binary=:all: \
  -r "$ROOT/backend/requirements.txt"
# The Lambda runtime already ships boto3/botocore; drop them to stay under the 250 MB limit.
rm -rf "$OUT"/worker/{boto3,botocore,s3transfer}* "$OUT"/worker/*/__pycache__
cp -r "$ROOT/backend/src/cutline" "$OUT/worker/"
mkdir -p "$OUT/worker/assets" && cp -r "$ROOT/backend/assets/fonts" "$OUT/worker/assets/"
(cd "$OUT/worker" && zip -qr -9 "$OUT/worker.zip" .)
du -sh "$OUT/worker" "$OUT"/*.zip
