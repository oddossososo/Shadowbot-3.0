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
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import chess
import chess.engine
import chess.polyglot

SOURCE = "shadowbot4-selfplay"


def apply_random_opening(board: chess.Board, rng: random.Random,
                         min_plies: int = 4, max_plies: int = 12) -> list[chess.Move]:
    """Apply a reproducible legal random opening; used by lightweight tests."""
    if not 0 <= min_plies <= max_plies <= 40:
        raise ValueError("opening plies must satisfy 0 <= min <= max <= 40")
    moves = []
    for _ in range(rng.randint(min_plies, max_plies)):
        if board.is_game_over(claim_draw=True):
            break
        move = rng.choice(list(board.legal_moves))
        board.push(move)
        moves.append(move)
    return moves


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


def _generate_single(engine_path: str, output: Path, games: int, depth: int,
                     max_plies: int, seed: int, book_zip: str,
                     opening_min_plies: int, opening_max_plies: int,
                     mistake_multiplier: int, mistake_threshold_cp: int,
                     move_timeout: float, game_timeout: float) -> None:
    rng = random.Random(seed)
    output.parent.mkdir(parents=True, exist_ok=True)
    failed = 0
    completed = 0
    with tempfile.TemporaryDirectory(prefix="shadowbot4-book-") as temp:
        reader = open_polyglot(book_zip, temp)
        try:
            with chess.engine.SimpleEngine.popen_uci(engine_path, timeout=move_timeout) as engine:
                engine.timeout = move_timeout
                options = {name.lower(): name for name in engine.options}
                config = {}
                if "threads" in options:
                    config[options["threads"]] = 1
                if "hash" in options:
                    config[options["hash"]] = 128
                if config:
                    engine.configure(config)

                # Write each completed game directly and flush it. If a later game
                # times out, earlier complete games remain recoverable on disk.
                with output.open("w", encoding="utf-8") as stream:
                    for game_no in range(1, games + 1):
                        board = chess.Board()
                        apply_opening(board, reader, rng,
                                      opening_min_plies, opening_max_plies)
                        game_id = f"shadowbot4-selfplay-{seed:010d}-{game_no:06d}"
                        # A fresh identity causes python-chess to send ucinewgame
                        # before each new game, preventing stale search state.
                        game_token = object()
                        positions = []
                        game_started = time.monotonic()
                        try:
                            for _ in range(max_plies):
                                if time.monotonic() - game_started > game_timeout:
                                    raise TimeoutError(f"game exceeded {game_timeout:.0f}s limit")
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
                        except (chess.engine.EngineError, RuntimeError, TimeoutError) as exc:
                            failed += 1
                            raise RuntimeError(
                                f"Pure self-play aborted on game {game_no}; "
                                "refusing to train on an incomplete/unreliable batch"
                            ) from exc

                        outcome = board.outcome(claim_draw=True)
                        if outcome is None:
                            print(f"game {game_no}: unfinished; excluded", flush=True)
                            continue
                        result_white = (0 if outcome.winner is None else
                                        1 if outcome.winner == chess.WHITE else -1)
                        split = "validation" if (completed + 1) % 5 == 0 else "train"
                        for index, row in enumerate(positions):
                            target_cp = max(-12000, min(
                                12000, 0.70 * row["cp"] + 0.30 * result_white * 1000.0
                            ))
                            mover = chess.Board(row["fen"]).turn
                            next_cp = positions[index + 1]["cp"] if index + 1 < len(positions) else row["cp"]
                            mover_sign = 1 if mover == chess.WHITE else -1
                            mistake_loss = mover_sign * (row["cp"] - next_cp)
                            payload = {
                                "source": SOURCE, "game_id": game_id,
                                "fen": row["fen"], "cp": row["cp"],
                                "target_cp": target_cp, "result": result_white,
                                "split": split, "mined": False,
                            }
                            stream.write(json.dumps(payload, separators=(",", ":")) + "\n")
                            if mistake_loss >= mistake_threshold_cp:
                                mined = dict(payload, mined=True, mistake_loss_cp=int(mistake_loss))
                                for _ in range(mistake_multiplier - 1):
                                    stream.write(json.dumps(mined, separators=(",", ":")) + "\n")
                        stream.flush()
                        completed += 1
                        print(f"game {game_no}: result={result_white}, "
                              f"positions={len(positions)}, split={split}", flush=True)
                if completed < 2:
                    raise RuntimeError(
                        f"Only {completed} complete self-play games were generated"
                    )
        finally:
            if reader is not None:
                reader.close()
    print(f"Pure Shadowbot self-play complete: {completed} games, "
          f"{failed} failed; dataset={output}", flush=True)



def generate(engine_path: str, output: Path, games: int, depth: int,
             max_plies: int, seed: int, book_zip: str,
             opening_min_plies: int, opening_max_plies: int,
             workers: int = 1, mistake_multiplier: int = 3,
             mistake_threshold_cp: int = 180, move_timeout: float = 45.0,
             game_timeout: float = 900.0) -> None:
    if workers == 1:
        return _generate_single(engine_path, output, games, depth, max_plies,
                                seed, book_zip, opening_min_plies,
                                opening_max_plies, mistake_multiplier,
                                mistake_threshold_cp, move_timeout, game_timeout)
    if games < workers * 2:
        raise ValueError("parallel generation requires at least two games per worker")
    counts = [games // workers + (1 if i < games % workers else 0)
              for i in range(workers)]
    parts = [output.with_name(f"{output.stem}.worker-{i}{output.suffix}")
             for i in range(workers)]
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(
                _generate_single, engine_path, parts[i], counts[i], depth,
                max_plies, seed + i * 1000003, book_zip, opening_min_plies,
                opening_max_plies, mistake_multiplier, mistake_threshold_cp,
                move_timeout, game_timeout
            ) for i in range(workers)]
            for future in futures:
                future.result()
        temp_output = output.with_suffix(output.suffix + ".tmp")
        seen_games = set()
        game_order = 0
        with temp_output.open("w", encoding="utf-8") as merged:
            for part in parts:
                with part.open(encoding="utf-8") as source:
                    for line in source:
                        row = json.loads(line)
                        if row.get("source") != SOURCE:
                            raise RuntimeError("refusing non-Shadowbot provenance row")
                        game_id = row.get("game_id")
                        if not isinstance(game_id, str) or not game_id:
                            raise RuntimeError("refusing self-play row without a game_id")
                        if game_id not in seen_games:
                            seen_games.add(game_id)
                            game_order += 1
                        # Assign validation by global game order, not per worker.
                        # This guarantees a validation split even in tiny 8-game smoke runs.
                        row["split"] = "validation" if game_order % 5 == 0 else "train"
                        merged.write(json.dumps(row, separators=(",", ":")) + "\n")
        temp_output.replace(output)
    else:
        for part in parts:
            part.unlink(missing_ok=True)
    print(f"Parallel pure Shadowbot self-play complete: {games} games, {workers} workers", flush=True)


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
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--mistake-multiplier", type=int, default=3)
    parser.add_argument("--mistake-threshold-cp", type=int, default=180)
    parser.add_argument("--move-timeout", type=float, default=45.0)
    parser.add_argument("--game-timeout", type=float, default=900.0)
    args = parser.parse_args()
    if not 2 <= args.games <= 1000:
        parser.error("--games must be between 2 and 1000")
    if not 1 <= args.depth <= 20 or not 10 <= args.max_plies <= 400:
        parser.error("depth must be 1..20 and max-plies 10..400")
    if not 0 <= args.opening_min_plies <= args.opening_max_plies <= 40:
        parser.error("opening plies must satisfy 0 <= min <= max <= 40")
    if not 1 <= args.workers <= 16 or args.games < args.workers * 2:
        parser.error("--workers must be 1..16 with at least two games per worker")
    if args.move_timeout <= 0 or args.game_timeout <= 0:
        parser.error("move/game timeouts must be positive")
    if not 1 <= args.mistake_multiplier <= 5 or not 50 <= args.mistake_threshold_cp <= 2000:
        parser.error("mistake mining multiplier must be 1..5 and threshold 50..2000 cp")
    generate(args.engine, Path(args.output), args.games, args.depth,
             args.max_plies, args.seed, args.book_zip,
             args.opening_min_plies, args.opening_max_plies,
             args.workers, args.mistake_multiplier, args.mistake_threshold_cp,
             args.move_timeout, args.game_timeout)


if __name__ == "__main__":
    main()
