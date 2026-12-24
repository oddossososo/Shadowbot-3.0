#!/usr/bin/env python3
"""Generate reproducible Shadowbot self-play PGNs for offline NNUE training.

Uses Shadowbot itself as both players. This is data generation, not an Elo claim:
the resulting games are teacher-annotated later by the independent UCI engines.
"""
from __future__ import annotations

import argparse
import random
from pathlib import Path

import chess
import chess.engine
import chess.pgn


def generate(engine_path: str, output: Path, games: int, depth: int,
             hash_mb: int, max_plies: int, seed: int) -> None:
    rng = random.Random(seed)
    output.parent.mkdir(parents=True, exist_ok=True)

    def open_engine():
        process = chess.engine.SimpleEngine.popen_uci(engine_path, timeout=30)
        options = {k.lower(): k for k in process.options}
        config = {}
        if "hash" in options:
            config[options["hash"]] = hash_mb
        if "threads" in options:
            config[options["threads"]] = 1
        if "ownbook" in options:
            config[options["ownbook"]] = False
        if config:
            process.configure(config)
        return process

    engine = open_engine()
    failed_games = 0
    completed_games = 0
    try:
        # Write to a temporary file so an interrupted run never looks complete.
        temp_output = output.with_suffix(output.suffix + ".tmp")
        with temp_output.open("w", encoding="utf-8") as stream:
            for number in range(1, games + 1):
                board = chess.Board()
                game = chess.pgn.Game()
                node = game
                for _ in range(rng.randint(0, 8)):
                    if board.is_game_over():
                        break
                    move = rng.choice(list(board.legal_moves))
                    board.push(move)
                    node = node.add_variation(move)
                game.headers["Event"] = "Shadowbot self-play training"
                game.headers["Site"] = "Shadowbot Railway trainer"
                game.headers["Round"] = str(number)
                game.headers["White"] = "Shadowbot"
                game.headers["Black"] = "Shadowbot"
                failed = False
                # Give each game its own python-chess game identity. This sends
                # UCI ucinewgame before the next game, clearing Shadowbot's TT,
                # killers and history so unrelated positions cannot contaminate
                # the next self-play game.
                game_token = object()
                for ply in range(max_plies):
                    if board.is_game_over(claim_draw=True):
                        break
                    try:
                        result = engine.play(
                            board, chess.engine.Limit(depth=depth), game=game_token
                        )
                    except chess.engine.EngineError as exc:
                        print(f"WARNING: self-play game {number} aborted: engine protocol error: {exc}", flush=True)
                        failed = True
                        break
                    if result.move is None or result.move not in board.legal_moves:
                        print(f"WARNING: self-play game {number} aborted: engine returned an illegal/no move", flush=True)
                        failed = True
                        break
                    board.push(result.move)
                    node = node.add_variation(result.move)
                if failed:
                    failed_games += 1
                    try:
                        engine.quit()
                    except Exception:
                        pass
                    engine = open_engine()
                    if failed_games > max(2, games // 10):
                        raise RuntimeError(
                            f"Too many self-play engine failures ({failed_games}/{games}); "
                            "stopping instead of training on unreliable games."
                        )
                    continue
                game.headers["Result"] = board.result(claim_draw=True)
                stream.write(str(game) + "\n\n")
                stream.flush()
                completed_games += 1
                print(f"self-play {number}/{games}: {game.headers['Result']} ({board.ply()} plies)", flush=True)
        if completed_games < 2:
            raise RuntimeError(f"Only {completed_games} complete self-play games were generated")
        temp_output.replace(output)
        print(f"Self-play finished: {completed_games} complete games, {failed_games} skipped", flush=True)
    finally:
        try:
            engine.quit()
        except Exception:
            pass

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--games", type=int, default=32)
    parser.add_argument("--depth", type=int, default=8)
    parser.add_argument("--hash-mb", type=int, default=128)
    parser.add_argument("--max-plies", type=int, default=180)
    parser.add_argument("--seed", type=int, default=20261219)
    args = parser.parse_args()
    if not 2 <= args.games <= 200:
        parser.error("--games must be between 2 and 200")
    if not 1 <= args.depth <= 20 or not 40 <= args.max_plies <= 400:
        parser.error("depth must be 1..20 and max-plies 40..400")
    generate(args.engine, args.output, args.games, args.depth,
             args.hash_mb, args.max_plies, args.seed)


if __name__ == "__main__":
    main()
