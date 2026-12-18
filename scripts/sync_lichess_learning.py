#!/usr/bin/env python3
"""Publish the verified Shadowbot FEN-to-WDL experience book to GitHub Pages."""

import json
import os
import tempfile
from pathlib import Path

# UPDATED: Live bot games are recorded only after engine-quality filtering.
VERIFIED = Path("docs/memory/verified-move-results.json")
# UPDATED: Self-play has its own filtered source, merged exactly once per rebuild.
SELFPLAY = Path("docs/memory/selfplay-results.json")
OUTPUT = Path("docs/memory/move-results.json")
META = Path("docs/memory/move-results-meta.json")


# UPDATED: Crash-safe atomic JSON writer used for both public book and metadata.
def atomic_json_write(path, value, pretty=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=path.name + "-", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            if pretty:
                json.dump(value, stream, indent=2, sort_keys=True)
            else:
                json.dump(value, stream, separators=(",", ":"), sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def read_book(path):
    if not path.is_file():
        return {}
    with path.open("r", encoding="utf-8") as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def merge_book(target, source):
    positions = 0
    move_games = 0
    for fen_key, move_map in source.items():
        if not isinstance(move_map, dict):
            continue
        for uci, stats in move_map.items():
            if not isinstance(stats, dict):
                continue
            destination = target.setdefault(fen_key, {}).setdefault(
                uci, {"w": 0, "d": 0, "l": 0}
            )
            for result in ("w", "d", "l"):
                count = max(0, int(stats.get(result, 0)))
                destination[result] = int(destination.get(result, 0)) + count
                move_games += count
            positions += 1
    return positions, move_games


def main():
    # UPDATED: Never rebuild the experience book from raw PGNs; that would
    # reintroduce moves which the live engine-quality filter deliberately skipped.
    memory = read_book(VERIFIED)
    verified_positions = len(memory)

    selfplay = read_book(SELFPLAY)
    selfplay_position_moves, selfplay_games = merge_book(memory, selfplay)

    # UPDATED: The public aggregate is regenerated from two non-overlapping sources.
    atomic_json_write(OUTPUT, memory)
    metadata = {
        "source": "Legacy WDL seed + engine-filtered live bot games + engine-filtered idle self-play",
        "experience_book_positions": verified_positions,
        "selfplay_position_moves": selfplay_position_moves,
        "selfplay_move_results": selfplay_games,
        "positions": len(memory),
        "minimum_games_per_move": max(
            3, min(5, int(os.environ.get("SHADOWBOT_LEARNING_MIN_GAMES", "3")))
        ),
        "minimum_smoothed_win_rate": float(
            os.environ.get("SHADOWBOT_LEARNING_MIN_WIN_RATE", "0.45")
        ),
    }
    atomic_json_write(META, metadata, pretty=True)
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
