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

GAMES="${SELFPLAY_GAMES:-16}"
DEPTH="${SELFPLAY_DEPTH:-4}"
EPOCHS="${TRAIN_EPOCHS:-2}"

echo "[trainer] Shadowbot 4.0 overnight run $STAMP"
echo "[trainer] generating $GAMES pure self-play games at depth $DEPTH"

# Generator rejects illegal moves and aborts the cycle if engine output is unreliable.
timeout 7h python -u shadowbot4/generate_selfplay.py \
  --engine "$ENGINE" \
  --output "$DATASET" \
  --games "$GAMES" \
  --depth "$DEPTH" \
  --max-plies 240 \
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
