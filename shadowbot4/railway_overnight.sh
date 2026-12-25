#!/usr/bin/env bash
set -Eeuo pipefail

ENGINE="/workspace/build-sb4/shadowbot4"
DATA="/data/shadowbot4"
mkdir -p "$DATA"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DATASET="$DATA/selfplay-$STAMP.jsonl"
CHECKPOINT="$DATA/sbnnue3-$STAMP.pt"
FLOAT="$DATA/sbnnue3-$STAMP.npz"
CANDIDATE="$DATA/sbnnue3-candidate-$STAMP.nnue"

# The trainer service is limited to 1 vCPU / 1 GiB. Keep each scheduled
# batch deterministic and bounded; environment overrides previously allowed
# 8 games at depth 5, which ran until the seven-hour watchdog killed the job.
GAMES=5
DEPTH=3
MAX_PLIES=240
EPOCHS=2

echo "[trainer] Shadowbot 4.0 bounded overnight run $STAMP"
echo "[trainer] generating $GAMES pure self-play games at depth $DEPTH (max plies $MAX_PLIES)"

# Generator rejects illegal moves and aborts the cycle if engine output is unreliable.
timeout 7h python -u shadowbot4/generate_selfplay.py \
  --engine "$ENGINE" \
  --output "$DATASET" \
  --games "$GAMES" \
  --depth "$DEPTH" \
  --max-plies "$MAX_PLIES" \
  --book-zip /workspace/DCbook_large.zip

test -s "$DATASET"
echo "[trainer] dataset generated; starting SBNNUE3 training"

RESUME_ARGS=()
if [[ -s "$DATA/latest.pt" ]]; then
  RESUME_ARGS=(--resume-checkpoint "$DATA/latest.pt")
fi

timeout 7h python -u shadowbot4/train_nnue3.py \
  --dataset "$DATASET" \
  --epochs "$EPOCHS" \
  --batch-size 2 \
  --threads 1 \
  --device cpu \
  --checkpoint-output "$CHECKPOINT" \
  --output "$FLOAT" \
  "${RESUME_ARGS[@]}"

test -s "$CHECKPOINT"
test -s "$FLOAT"
python -u shadowbot4/export_nnue3.py --input "$FLOAT" --output "$CANDIDATE"
test -s "$CANDIDATE"

# Keep a resumable checkpoint and a candidate network on the persistent volume.
cp "$CHECKPOINT" "$DATA/latest.pt"
cp "$CANDIDATE" "$DATA/latest-candidate.nnue"
echo "[trainer] SUCCESS: candidate saved at $CANDIDATE"
echo "[trainer] Candidate is not auto-promoted into the live bot."
