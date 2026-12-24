#!/usr/bin/env python3
"""Generate SBNNUE3 rows from Shadowbot 4.0 playing both sides.

Only Shadowbot supplies moves and evaluation labels. There is deliberately no
external-engine sparring or teacher-label mode in this training data generator.
"""
from __future__ import annotations

import argparse
import json
import random
import tempfile
import zipfile
from pathlib import Path

import chess
import chess.engine
import chess.polyglot

SOURCE = "shadowbot4-selfplay"


def cp_white(engine: chess.engine.SimpleEngine, board: chess.Board, depth: int) -> int:
    info = engine.analyse(board, chess.engine.Limit(depth=depth))
    score = info["score"].pov(chess.WHITE).score(mate_score=12000)
    return int(score if score is not None else 0)


def open_polyglot(zip_path: str, temp_dir: str) -> chess.polyglot.MemoryMappedReader | None:
    path = Path(zip_path)
    if not path.is_file():
        return None
    with zipfile.ZipFile(path) as archive:
        member = next((name for name in archive.namelist()
                       if name.lower().endswith(".bin")), None)
        if member is None:
            return None
        target = Path(temp_dir) / "openings.bin"
        with archive.open(member) as source, target.open("wb") as destination:
            destination.write(source.read())
    if target.stat().st_size == 0 or target.stat().st_size % 16:
        raise ValueError("Polyglot book has invalid 16-byte entry alignment")
    return chess.polyglot.open_reader(str(target))


def apply_opening(board: chess.Board, reader, rng: random.Random,
                  min_plies: int, max_plies: int) -> None:
    target = rng.randint(min_plies, max_plies)
    for _ in range(target):
        if board.is_game_over(claim_draw=True):
            break
        legal = list(board.legal_moves)
        entries = [entry for entry in reader.find_all(board)
                   if entry.move in legal] if reader else []
        if entries:
            move = rng.choices(entries, weights=[max(1, entry.weight)
                                                 for entry in entries])[0].move
        else:
            move = rng.choice(legal)
        board.push(move)


def generate(engine_path: str, output: Path, games: int, depth: int,
             max_plies: int, seed: int, book_zip: str,
             opening_min_plies: int, opening_max_plies: int) -> None:
    rng = random.Random(seed)
    output.parent.mkdir(parents=True, exist_ok=True)
    failed = 0
    completed = 0
    with tempfile.TemporaryDirectory(prefix="shadowbot4-book-") as temp:
        reader = open_polyglot(book_zip, temp)
        try:
            with chess.engine.SimpleEngine.popen_uci(engine_path, timeout=30) as engine:
                options = {name.lower(): name for name in engine.options}
                config = {}
                if "threads" in options:
                    config[options["threads"]] = 1
                if "hash" in options:
                    config[options["hash"]] = 128
                if config:
                    engine.configure(config)

                temp_output = output.with_suffix(output.suffix + ".tmp")
                with temp_output.open("w", encoding="utf-8") as stream:
                    for game_no in range(1, games + 1):
                        board = chess.Board()
                        apply_opening(board, reader, rng,
                                      opening_min_plies, opening_max_plies)
                        game_id = f"shadowbot4-selfplay-{game_no:06d}"
                        # A fresh identity causes python-chess to send ucinewgame
                        # before each new game, preventing stale search state.
                        game_token = object()
                        positions = []
                        try:
                            for _ in range(max_plies):
                                if board.is_game_over(claim_draw=True):
                                    break
                                result = engine.play(
                                    board, chess.engine.Limit(depth=depth),
                                    game=game_token, info=chess.engine.INFO_SCORE
                                )
                                if result.move is None or result.move not in board.legal_moves:
                                    raise RuntimeError("Shadowbot returned an illegal/no move")
                                score = result.info.get("score")
                                cp = (score.pov(chess.WHITE).score(mate_score=12000)
                                      if score is not None else cp_white(engine, board, depth))
                                positions.append({"fen": board.fen(), "cp": int(cp or 0)})
                                board.push(result.move)
                        except (chess.engine.EngineError, RuntimeError) as exc:
                            failed += 1
                            print(f"game {game_no}: aborted: {exc}", flush=True)
                            if failed > max(2, games // 10):
                                raise RuntimeError(
                                    f"Too many self-play failures ({failed}/{games})"
                                ) from exc
                            continue

                        outcome = board.outcome(claim_draw=True)
                        if outcome is None:
                            print(f"game {game_no}: unfinished; excluded", flush=True)
                            continue
                        result_white = (0 if outcome.winner is None else
                                        1 if outcome.winner == chess.WHITE else -1)
                        split = "validation" if game_no % 5 == 0 else "train"
                        for row in positions:
                            target_cp = max(-12000, min(
                                12000, 0.70 * row["cp"] + 0.30 * result_white * 1000.0
                            ))
                            payload = {
                                "source": SOURCE,
                                "game_id": game_id,
                                "fen": row["fen"],
                                "cp": row["cp"],
                                "target_cp": target_cp,
                                "result": result_white,
                                "split": split,
                                "mined": False,
                            }
                            stream.write(json.dumps(payload, separators=(",", ":")) + "\n")
                        stream.flush()
                        completed += 1
                        print(f"game {game_no}: result={result_white}, "
                              f"positions={len(positions)}, split={split}", flush=True)
                if completed < 2:
                    raise RuntimeError(
                        f"Only {completed} complete self-play games were generated"
                    )
                temp_output.replace(output)
        finally:
            if reader is not None:
                reader.close()
    print(f"Pure Shadowbot self-play complete: {completed} games, "
          f"{failed} failed; dataset={output}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--output", default="training/data/shadowbot4-selfplay.jsonl")
    parser.add_argument("--games", type=int, default=32)
    parser.add_argument("--depth", type=int, default=8)
    parser.add_argument("--max-plies", type=int, default=240)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--book-zip", default="DCbook_large.zip")
    parser.add_argument("--opening-min-plies", type=int, default=4)
    parser.add_argument("--opening-max-plies", type=int, default=12)
    args = parser.parse_args()
    if not 2 <= args.games <= 200:
        parser.error("--games must be between 2 and 200")
    if not 1 <= args.depth <= 20 or not 10 <= args.max_plies <= 400:
        parser.error("depth must be 1..20 and max-plies 10..400")
    if not 0 <= args.opening_min_plies <= args.opening_max_plies <= 40:
        parser.error("opening plies must satisfy 0 <= min <= max <= 40")
    generate(args.engine, Path(args.output), args.games, args.depth,
             args.max_plies, args.seed, args.book_zip,
             args.opening_min_plies, args.opening_max_plies)


if __name__ == "__main__":
    main()
