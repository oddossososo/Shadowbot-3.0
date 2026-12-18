#!/usr/bin/env python3
"""Build a deduplicated, game-split, three-teacher dataset for Shadowbot.

Each output line is one position (JSONL). Scores are always White POV.
This tool is offline and never runs from the live Lichess move loop.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

import chess
import chess.engine
import chess.pgn

DEFAULT_WEIGHTS = {"stockfish": 0.50, "lc0": 0.30, "reckless": 0.20}


def parse_weights(raw: str) -> dict[str, float]:
    values = {}
    for item in raw.split(","):
        name, sep, value = item.partition("=")
        if not sep:
            raise ValueError(f"Invalid teacher weight: {item!r}; use name=value")
        values[name.strip().lower()] = float(value)
    if set(values) != set(DEFAULT_WEIGHTS):
        raise ValueError("Weights must specify stockfish, lc0 and reckless exactly once")
    if any(v < 0 for v in values.values()) or sum(values.values()) <= 0:
        raise ValueError("Teacher weights must be non-negative and have a positive sum")
    total = sum(values.values())
    return {k: v / total for k, v in values.items()}


def stable_game_split(game_key: str, validation_percent: int) -> str:
    digest = hashlib.sha256(game_key.encode("utf-8")).digest()
    bucket = int.from_bytes(digest[:8], "big") % 100
    return "validation" if bucket < validation_percent else "train"


def atomic_write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def build_dataset(pgn_path: Path, output: Path, engines: dict[str, str],
                  depth: int, max_positions: int, weights: dict[str, float],
                  validation_percent: int) -> dict:
    if set(engines) != set(DEFAULT_WEIGHTS):
        raise ValueError("All three teacher engine paths are required")
    missing = [f"{name}={path}" for name, path in engines.items() if not Path(path).is_file()]
    if missing:
        raise FileNotFoundError("Teacher executable(s) missing: " + ", ".join(missing))

    opened = {}
    rows_by_fen = {}
    games_seen = 0
    try:
        for name, path in engines.items():
            opened[name] = chess.engine.SimpleEngine.popen_uci(path, timeout=60)
        with pgn_path.open("r", encoding="utf-8", errors="replace") as pgn:
            while len(rows_by_fen) < max_positions:
                game = chess.pgn.read_game(pgn)
                if game is None:
                    break
                games_seen += 1
                headers = game.headers
                game_key = "|".join((headers.get("Site", ""), headers.get("Date", ""),
                                     headers.get("Round", ""), headers.get("White", ""),
                                     headers.get("Black", ""), str(games_seen)))
                result = headers.get("Result")
                result_value = {"1-0": 1, "0-1": -1, "1/2-1/2": 0}.get(result)
                split = stable_game_split(game_key, validation_percent)
                board = game.board()
                for ply, move in enumerate(game.mainline_moves()):
                    if len(rows_by_fen) >= max_positions:
                        break
                    if board.is_valid() and not board.is_game_over():
                        fen = board.fen()
                        if fen not in rows_by_fen:
                            teacher_scores = {}
                            for name, engine in opened.items():
                                info = engine.analyse(board, chess.engine.Limit(depth=depth))
                                score = info["score"].pov(chess.WHITE).score(mate_score=10000)
                                if score is None:
                                    break
                                teacher_scores[name] = {"cp": int(score), "depth": depth}
                            if len(teacher_scores) == 3:
                                consensus = round(sum(weights[n] * teacher_scores[n]["cp"]
                                                      for n in weights))
                                rows_by_fen[fen] = {
                                    "format": 2,
                                    "fen": fen,
                                    "teachers": teacher_scores,
                                    "teacher_weights": weights,
                                    "consensus_cp": consensus,
                                    "result": result_value,
                                    "source": "pgn",
                                    "game_id": hashlib.sha256(game_key.encode()).hexdigest()[:16],
                                    "ply": ply,
                                    "split": split,
                                }
                    board.push(move)
    finally:
        for engine in opened.values():
            try:
                engine.quit()
            except Exception:
                pass

    rows = list(rows_by_fen.values())
    if len(rows) < 100:
        raise ValueError(f"Only {len(rows)} unique positions collected; at least 100 are required. No dataset written.")
    train_count = sum(row["split"] == "train" for row in rows)
    validation_count = len(rows) - train_count
    if not train_count or not validation_count:
        raise ValueError("Dataset needs both training and validation games; add more PGNs.")
    atomic_write_jsonl(output, rows)
    summary = {
        "format": 2,
        "dataset": str(output),
        "positions": len(rows),
        "games_seen": games_seen,
        "train_positions": train_count,
        "validation_positions": validation_count,
        "teachers": list(engines),
        "weights": weights,
        "depth": depth,
        "deduplicated_by": "full_fen",
    }
    output.with_suffix(output.suffix + ".summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pgn", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("training/teacher-dataset-v2.jsonl"))
    parser.add_argument("--stockfish", default=os.getenv("STOCKFISH_ENGINE_PATH", ""))
    parser.add_argument("--lc0", default=os.getenv("LC0_ENGINE_PATH", ""))
    parser.add_argument("--reckless", default=os.getenv("RECKLESS_ENGINE_PATH", ""))
    parser.add_argument("--depth", type=int, default=16)
    parser.add_argument("--max-positions", type=int, default=10000)
    parser.add_argument("--validation-percent", type=int, default=20)
    parser.add_argument("--weights", default="stockfish=0.50,lc0=0.30,reckless=0.20")
    args = parser.parse_args()
    if not 10 <= args.validation_percent <= 40:
        parser.error("--validation-percent must be between 10 and 40")
    if args.depth < 1 or args.max_positions < 100:
        parser.error("--depth must be positive and --max-positions at least 100")
    engines = {"stockfish": args.stockfish, "lc0": args.lc0, "reckless": args.reckless}
    summary = build_dataset(args.pgn, args.output, engines, args.depth,
                            args.max_positions, parse_weights(args.weights),
                            args.validation_percent)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
