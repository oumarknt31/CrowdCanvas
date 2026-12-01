#!/bin/zsh
# Resumable atlas build: retries Blender if it crashes (finished assets are skipped).
# Usage: blender_assets/run_build.sh <out_dir> [build_atlas.py args...]
out=$1; shift
for attempt in 1 2 3 4 5 6; do
  blender -b --factory-startup --python "$(dirname $0)/build_atlas.py" -- --out "$out" "$@" && exit 0
  echo "blender exited non-zero (attempt $attempt); resuming" >&2
done
exit 1
