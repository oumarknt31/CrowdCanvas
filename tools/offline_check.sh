#!/bin/zsh
# Stage 11: run the supported workflow with ALL network access denied by the macOS sandbox.
# Usage: tools/offline_check.sh [out_dir]
set -e
cd "$(dirname $0)/.."
OUT=${1:-evidence/stage11/offline}
mkdir -p $OUT
PROFILE='(version 1)(allow default)(deny network*)'
echo "1) network really blocked inside the sandbox?"
if sandbox-exec -p "$PROFILE" curl -s -m 5 https://example.com >/dev/null 2>&1; then echo "FAIL: network reachable"; exit 1; else echo "OK: network blocked"; fi
echo "2) import + analysis + placement + optimisation + render (people style, frozen preset)"
sandbox-exec -p "$PROFILE" .venv/bin/python -m crowd_art.cli run references/pair_02/input.jpg $OUT/project --opt-iterations 3
echo "3) reopen project + tiled 6400 px export from the saved scene (PNG + TIFF)"
sandbox-exec -p "$PROFILE" .venv/bin/python -m crowd_art.cli export $OUT/project/project.json $OUT/export_6400.png --long 6400
sandbox-exec -p "$PROFILE" .venv/bin/python -m crowd_art.cli export $OUT/project/project.json $OUT/export_2000.tif --long 2000 --format tiff
echo "4) other styles"
sandbox-exec -p "$PROFILE" .venv/bin/python -m crowd_art.cli run references/pair_02/input.jpg $OUT/project_butterflies --style butterflies --no-optimize
echo "5) determinism: same input + settings + seed twice -> identical canonical scene; export bytes identical"
sandbox-exec -p "$PROFILE" .venv/bin/python -m crowd_art.cli run references/pair_02/input.jpg $OUT/project_repeat --opt-iterations 3
.venv/bin/python -c "import json,sys; a=json.load(open('$OUT/project/project.json'))['scene_hash']; b=json.load(open('$OUT/project_repeat/project.json'))['scene_hash']; print('scene hash', a[:16], b[:16]); sys.exit(a!=b)"
sandbox-exec -p "$PROFILE" .venv/bin/python -m crowd_art.cli export $OUT/project_repeat/project.json $OUT/export_6400_repeat.png --long 6400
cmp $OUT/export_6400.png $OUT/export_6400_repeat.png && echo "OK: 6400 px exports byte-identical"
echo "6) test suite"
sandbox-exec -p "$PROFILE" .venv/bin/python -m pytest -q tests
echo "ALL OFFLINE STEPS COMPLETED"
