# Shadowbot teacher dataset format (v2)

The canonical new training corpus is JSON Lines: one position per line in
`training/teacher-dataset-v2.jsonl`. Each record stores a full FEN, the three
independent teacher scores in White-perspective centipawns, normalized teacher
weights, their weighted consensus, optional PGN result, source, game ID, ply,
and a game-level train/validation split.

## Build

Install the repository requirements, then provide PGNs and all three UCI
executables:

```bash
python training/build_teacher_dataset.py --pgn games.pgn \
  --stockfish /path/to/stockfish --lc0 /path/to/lc0 \
  --reckless /path/to/reckless --depth 16 --max-positions 10000
```

Weights default to Stockfish 50%, Lc0 30%, Reckless 20%. Override with
`--weights stockfish=0.5,lc0=0.3,reckless=0.2`; values are normalized.

## Data integrity

- Positions are deduplicated by full FEN.
- Train/validation assignment is deterministic and grouped by source game,
  preventing positions from one game leaking across both splits.
- The builder requires at least 100 unique positions and both splits.
- Writes are atomic; failed collection does not replace an existing dataset.
- Scores use White POV consistently.
- Teacher executables are required; missing teachers cause a clear failure.
- This dataset builder is offline and is not imported by the live bot.

## Legacy archives

Existing `docs/memory/teacher-training*.json` files are historical format-1
artifacts. They are retained unchanged for provenance and must not be mixed
into v2 training without an explicit migration and validation step.
