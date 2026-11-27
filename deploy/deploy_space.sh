#!/usr/bin/env bash
# Deploy the game + backend to a free Hugging Face Space.
#   1. Unity menu "Syndrome Defender > Build WebGL"  (creates backend/webgl)
#   2. backend/.venv/bin/hf auth login                (once, with a WRITE token)
#   3. deploy/deploy_space.sh <hf-username>/syndrome-defender
set -euo pipefail
SPACE="${1:?usage: deploy/deploy_space.sh <hf-username>/<space-name>}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HF="$ROOT/backend/.venv/bin/hf"

[ -f "$ROOT/backend/webgl/index.html" ] || { echo "No WebGL build. In Unity: Syndrome Defender > Build WebGL"; exit 1; }

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
cp "$ROOT/deploy/space/Dockerfile" "$ROOT/deploy/space/README.md" "$STAGE/"
mkdir -p "$STAGE/backend"
cp "$ROOT/backend/requirements.txt" "$STAGE/backend/"
rsync -a --exclude __pycache__ "$ROOT/backend/syndrome_defender" "$STAGE/backend/"
rsync -a "$ROOT/backend/webgl" "$STAGE/backend/"

"$HF" repos create "$SPACE" --repo-type space --space-sdk docker --public --exist-ok
"$HF" upload "$SPACE" "$STAGE" . --repo-type space --commit-message "Deploy Syndrome Defender"

USER_PART="${SPACE%%/*}"; NAME_PART="${SPACE##*/}"
echo
echo "Uploaded. The Space builds for a few minutes, then the game is live at:"
echo "  https://huggingface.co/spaces/$SPACE"
echo "  https://$(echo "$USER_PART-$NAME_PART" | tr '[:upper:]_.' '[:lower:]--').hf.space/play/"
