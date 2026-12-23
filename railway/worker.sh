#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="${ROOT_DIR:-/workspace}"
DATA="${DATA_DIR:-/data}"
mkdir -p "$DATA/runs" "$DATA/latest"
cd "$ROOT"

if [[ ! -x build/shadowbot ]]; then
  cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
  cmake --build build --parallel "${BUILD_JOBS:-2}"
fi

# A volume-backed lock prevents accidental duplicate training workers.
exec 9>"$DATA/.worker.lock"
until flock -n 9; do
  echo "[railway] Another worker owns the data volume; waiting."
  sleep 30
done

log() { printf '[railway] %s %s\n' "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" "$*"; }
mark_done() { printf '%s\n' "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" > "$1.tmp"; mv "$1.tmp" "$1"; }
run_stage() {
  local marker="$1"; shift
  if [[ -f "$marker" ]]; then
    log "Already complete: $(basename "$marker")"
    return
  fi
  log "Starting: $(basename "$marker")"
  "$@"
  mark_done "$marker"
  log "Completed: $(basename "$marker")"
}

CYCLE="$(date -u +%G-W%V)"
  RUN="$DATA/runs/$CYCLE"
  mkdir -p "$RUN/data" "$RUN/artifacts"
  log "Training cycle $CYCLE"

  if [[ ! -f "$RUN/pgn-ready" ]]; then
    : > "$RUN/data/overnight.pgn.tmp"
    if [[ -n "${PGN_URL:-}" ]]; then
      if [[ ! -s "$RUN/data/external.pgn" ]]; then
        curl --fail --location --retry 5 --retry-all-errors "$PGN_URL" -o "$RUN/data/external.pgn.tmp"
        test -s "$RUN/data/external.pgn.tmp"
        mv "$RUN/data/external.pgn.tmp" "$RUN/data/external.pgn"
      fi
      cat "$RUN/data/external.pgn" >> "$RUN/data/overnight.pgn.tmp"
    fi
    # Review the bot's own historical Lichess games as additional training PGNs.
    # The username and cap are configurable; a failed export is non-fatal because
    # self-play and any PGN_URL corpus remain available.
    LICHESS_USER="${LICHESS_BOT_USERNAME:-OfficalShadowBot}"
    LICHESS_MAX="${LICHESS_MAX_GAMES:-500}"
    if [[ -n "$LICHESS_USER" ]]; then
      log "Fetching up to $LICHESS_MAX past Lichess games for $LICHESS_USER"
      if curl --fail --location --retry 3 --retry-all-errors \
        -H "Accept: application/x-chess-pgn" \
        "https://lichess.org/api/games/user/$LICHESS_USER?max=$LICHESS_MAX&moves=true&evals=true&clocks=false&opening=false" \
        -o "$RUN/data/lichess-past-games.pgn.tmp"; then
        if [[ -s "$RUN/data/lichess-past-games.pgn.tmp" ]]; then
          mv "$RUN/data/lichess-past-games.pgn.tmp" "$RUN/data/lichess-past-games.pgn"
          cat "$RUN/data/lichess-past-games.pgn" >> "$RUN/data/overnight.pgn.tmp"
          log "Added historical Lichess PGNs to the teacher-review corpus"
        else
          rm -f "$RUN/data/lichess-past-games.pgn.tmp"
          log "Lichess returned no past games; continuing with other PGNs"
        fi
      else
        rm -f "$RUN/data/lichess-past-games.pgn.tmp"
        log "Lichess game export unavailable; continuing with other PGNs"
      fi
    fi
    if [[ ! -s "$RUN/data/selfplay.pgn" ]]; then
      python training/generate_selfplay.py \
        --engine build/shadowbot \
        --output "$RUN/data/selfplay.pgn.tmp" \
        --games "${SELFPLAY_GAMES:-32}" \
        --depth "${SELFPLAY_DEPTH:-8}" \
        --seed "${SELFPLAY_SEED:-20261220}"
      test -s "$RUN/data/selfplay.pgn.tmp"
      mv "$RUN/data/selfplay.pgn.tmp" "$RUN/data/selfplay.pgn"
    fi
    cat "$RUN/data/selfplay.pgn" >> "$RUN/data/overnight.pgn.tmp"
    test -s "$RUN/data/overnight.pgn.tmp"
    mv "$RUN/data/overnight.pgn.tmp" "$RUN/data/overnight.pgn"
    mark_done "$RUN/pgn-ready"
  fi

  if [[ -n "${LC0_WEIGHTS_URL:-}" && ! -s "$DATA/lc0-network.pb.gz" ]]; then
    log "Downloading optional Lc0 network"
    if curl --fail --location --retry 3 --retry-all-errors "$LC0_WEIGHTS_URL" -o "$DATA/lc0-network.pb.gz.tmp"; then
      mv "$DATA/lc0-network.pb.gz.tmp" "$DATA/lc0-network.pb.gz"
    else
      rm -f "$DATA/lc0-network.pb.gz.tmp"
      log "Lc0 network unavailable; Triumviratus will be used as fallback"
    fi
  fi

  export LC0_WEIGHTS_PATH="$DATA/lc0-network.pb.gz"

  # Pull the complete published move-outcome memory before every training run.
  # This is consumed directly by train_nnue.py, not merely stored as metadata.
  MEMORY_URL="${MOVE_RESULTS_URL:-https://oddossososo.github.io/Shadowbot-4.0/memory/move-results.json}"
  curl --fail --location --retry 5 --retry-all-errors "$MEMORY_URL" \
    -o "$RUN/data/move-results.json.tmp"
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert isinstance(d,dict) and d' "$RUN/data/move-results.json.tmp"
  mv "$RUN/data/move-results.json.tmp" "$RUN/data/move-results.json"

  run_stage "$RUN/dataset-ready" python /opt/teachers/build_teacher_dataset.py \
    --pgn "$RUN/data/overnight.pgn" \
    --output "$RUN/data/teacher-dataset.jsonl" \
    --stockfish "$STOCKFISH_ENGINE_PATH" \
    --lc0 "$LC0_ENGINE_PATH" \
    --reckless "$RECKLESS_ENGINE_PATH" \
    --weights "${TEACHER_WEIGHTS:-stockfish=0.50,lc0=0.30,reckless=0.20,triumviratus=0.30}" \
    --depth "${TEACHER_DEPTH:-12}" \
    --max-positions "${MAX_POSITIONS:-20000}"

  if [[ ! -f "$RUN/nnue-ready" ]]; then
    log "Training SBNNUE2 network"
    python /opt/teachers/train_nnue.py \
      --dataset "$RUN/data/teacher-dataset.jsonl" \
      --move-results "$RUN/data/move-results.json" \
      --output "$RUN/artifacts/shadowbot-sbnnue2.nnue" \
      --epochs "${TRAIN_EPOCHS:-24}" --wdl-lambda 0.25 \
      --checkpoint "$RUN/artifacts/training-checkpoint.pkl"
    test -s "$RUN/artifacts/shadowbot-sbnnue2.nnue"
    mark_done "$RUN/nnue-ready"
  fi

  run_stage "$RUN/validated" bash -c '
    printf "uci\nsetoption name NNUEFile value '"$RUN"'/artifacts/shadowbot-sbnnue2.nnue\nisready\nposition startpos\ngo depth 4\nquit\n" |
      build/shadowbot | tee "'"$RUN"'/nnue-validation.txt"
    grep -q "NNUE loaded" "'"$RUN"'/nnue-validation.txt"
    grep -Eq "^bestmove [a-h][1-8][a-h][1-8][qrbn]?$" "'"$RUN"'/nnue-validation.txt"
  '

  run_stage "$RUN/sf2200-ready" cutechess-cli \
    -engine cmd=build/shadowbot name=Shadowbot option.NNUEFile="$RUN/artifacts/shadowbot-sbnnue2.nnue" \
    -engine cmd="$STOCKFISH_ENGINE_PATH" name=Stockfish-2200 option.UCI_LimitStrength=true option.UCI_Elo=2200 \
    -each tc="${GAUNTLET_TC:-10+0.1}" -rounds "${GAUNTLET_ROUNDS:-10}" -repeat -concurrency "${GAUNTLET_CONCURRENCY:-2}" \
    -pgnout "$RUN/artifacts/sbnnue2-vs-sf2200.pgn"
  run_stage "$RUN/sf2400-ready" cutechess-cli \
    -engine cmd=build/shadowbot name=Shadowbot option.NNUEFile="$RUN/artifacts/shadowbot-sbnnue2.nnue" \
    -engine cmd="$STOCKFISH_ENGINE_PATH" name=Stockfish-2400 option.UCI_LimitStrength=true option.UCI_Elo=2400 \
    -each tc="${GAUNTLET_TC:-10+0.1}" -rounds "${GAUNTLET_ROUNDS:-10}" -repeat -concurrency "${GAUNTLET_CONCURRENCY:-2}" \
    -pgnout "$RUN/artifacts/sbnnue2-vs-sf2400.pgn"

  cp "$RUN/artifacts/shadowbot-sbnnue2.nnue" "$DATA/latest/shadowbot-sbnnue2.nnue.tmp"
  mv "$DATA/latest/shadowbot-sbnnue2.nnue.tmp" "$DATA/latest/shadowbot-sbnnue2.nnue"
  cp "$RUN/data/teacher-dataset.jsonl.summary.json" "$DATA/latest/teacher-dataset-summary.json"
  if [[ -n "${GITHUB_TOKEN:-}" ]]; then
    python railway/publish_nnue.py "$DATA/latest/shadowbot-sbnnue2.nnue"
  else
    log "GITHUB_TOKEN not set; NNUE saved on the Railway volume but not published to GitHub"
  fi
  mark_done "$RUN/complete"
log "Cycle $CYCLE complete; exiting so Railway can schedule the next budget-capped run."
