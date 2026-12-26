#!/usr/bin/env python3
"""SPSA tuner for Shadowbot UCI spin options.

Each iteration tests theta+c*Delta and theta-c*Delta against the same
baseline on paired opening positions with colors reversed. It writes the
parameter trajectory as JSONL. It never changes engine source or promotes a
candidate automatically: inspect results and run a larger SPRT before adoption.

Requires: pip install python-chess
"""
from __future__ import annotations

import argparse
import json
import math
import random
import sys
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.engine
import chess.pgn


@dataclass
class Parameter:
    name: str
    value: float
    minimum: float
    maximum: float
    step: int

    def clamp(self, value: float) -> int:
        snapped = round(value / self.step) * self.step
        return int(max(self.minimum, min(self.maximum, snapped)))


def load_parameters(path: Path) -> list[Parameter]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    params = [Parameter(**item) for item in raw["parameters"]]
    if not params:
        raise ValueError("parameter file contains no parameters")
    names = [p.name.lower() for p in params]
    if len(names) != len(set(names)):
        raise ValueError("duplicate UCI parameter names")
    for p in params:
        if p.step <= 0 or p.minimum >= p.maximum or not p.minimum <= p.value <= p.maximum:
            raise ValueError(f"invalid bounds/value for {p.name}")
    return params


def load_openings(path: Path, limit: int) -> list[chess.Board]:
    boards: list[chess.Board] = []
    with path.open(encoding="utf-8") as stream:
        while len(boards) < limit:
            game = chess.pgn.read_game(stream)
            if game is None:
                break
            board = game.board()
            for move in game.mainline_moves():
                board.push(move)
            if not board.is_game_over():
                boards.append(board)
    if not boards:
        raise ValueError(f"no usable opening positions in {path}")
    return boards


def score_game(candidate: str, baseline: str, candidate_options: dict[str, int],
               baseline_options: dict[str, int], start: chess.Board,
               limit: chess.engine.Limit, candidate_color: chess.Color,
               hash_mb: int) -> float:
    engines: list[chess.engine.SimpleEngine] = []
    try:
        candidate_engine = chess.engine.SimpleEngine.popen_uci(candidate, timeout=30)
        engines.append(candidate_engine)
        baseline_engine = chess.engine.SimpleEngine.popen_uci(baseline, timeout=30)
        engines.append(baseline_engine)
        for engine in engines:
            options = {key.lower(): key for key in engine.options}
            config = {}
            if "hash" in options:
                config[options["hash"]] = hash_mb
            if "threads" in options:
                config[options["threads"]] = 1
            if "ownbook" in options:
                config[options["ownbook"]] = False
            engine.configure(config)
        c_options = {next((k for k in candidate_engine.options if k.lower() == n.lower()), n): v
                     for n, v in candidate_options.items()}
        b_options = {next((k for k in baseline_engine.options if k.lower() == n.lower()), n): v
                     for n, v in baseline_options.items()}
        if c_options:
            candidate_engine.configure(c_options)
        if b_options:
            baseline_engine.configure(b_options)

        board = start.copy()
        for _ in range(240):
            if board.is_game_over(claim_draw=True):
                break
            is_candidate_turn = board.turn == candidate_color
            engine = candidate_engine if is_candidate_turn else baseline_engine
            result = engine.play(board, limit)
            if result.move is None or result.move not in board.legal_moves:
                return 0.0 if is_candidate_turn else 1.0
            board.push(result.move)
        outcome = board.result(claim_draw=True)
        if outcome == "1/2-1/2":
            return 0.5
        candidate_won = (outcome == "1-0") == (candidate_color == chess.WHITE)
        return 1.0 if candidate_won else 0.0
    finally:
        for engine in engines:
            try:
                engine.quit()
            except Exception:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, help="candidate Shadowbot UCI executable")
    parser.add_argument("--baseline", required=True, help="baseline Shadowbot UCI executable")
    parser.add_argument("--parameters", type=Path, required=True, help="JSON UCI spin parameter bounds")
    parser.add_argument("--openings", type=Path, required=True, help="PGN of opening positions")
    parser.add_argument("--output", type=Path, default=Path("spsa-results.jsonl"))
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--pairs", type=int, default=4, help="paired opening positions per iteration")
    parser.add_argument("--depth", type=int, default=8)
    parser.add_argument("--hash-mb", type=int, default=64)
    parser.add_argument("--seed", type=int, default=20261226)
    parser.add_argument("--alpha", type=float, default=0.602)
    parser.add_argument("--gamma", type=float, default=0.101)
    parser.add_argument("--a", type=float, default=1.0)
    parser.add_argument("--c", type=float, default=0.2)
    args = parser.parse_args()
    if args.iterations < 1 or args.pairs < 1 or args.depth < 1:
        parser.error("iterations, pairs, and depth must be positive")

    rng = random.Random(args.seed)
    params = load_parameters(args.parameters)
    openings = load_openings(args.openings, max(args.pairs, args.iterations * args.pairs))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    limit = chess.engine.Limit(depth=args.depth)
    theta = [p.value for p in params]
    baseline_options = {p.name: p.clamp(p.value) for p in params}
    total_games = 0

    with args.output.open("a", encoding="utf-8") as out:
        for iteration in range(1, args.iterations + 1):
            ak = args.a / ((iteration + 10) ** args.alpha)
            ck = args.c / (iteration ** args.gamma)
            delta = [rng.choice((-1.0, 1.0)) for _ in params]
            plus = [p.clamp(t + ck * d * p.step) for p, t, d in zip(params, theta, delta)]
            minus = [p.clamp(t - ck * d * p.step) for p, t, d in zip(params, theta, delta)]
            plus_score = minus_score = 0.0
            positions = rng.sample(openings, k=min(args.pairs, len(openings)))
            games = 0
            for board in positions:
                for candidate_color in (chess.WHITE, chess.BLACK):
                    plus_score += score_game(args.candidate, args.baseline,
                        dict(zip((p.name for p in params), plus)), baseline_options,
                        board, limit, candidate_color, args.hash_mb)
                    minus_score += score_game(args.candidate, args.baseline,
                        dict(zip((p.name for p in params), minus)), baseline_options,
                        board, limit, candidate_color, args.hash_mb)
                    games += 2
            total_games += games
            # Scores are normalized to [0,1] per game; paired color reversal
            # reduces opening/color noise. SPSA estimates each coordinate gradient.
            y_plus = plus_score / (2 * len(positions))
            y_minus = minus_score / (2 * len(positions))
            gradient = [(y_plus - y_minus) / (2.0 * ck * d) for d in delta]
            theta = [p.clamp(t + ak * g * p.step) for p, t, g in zip(params, theta, gradient)]
            row = {
                "iteration": iteration, "games": games, "total_games": total_games,
                "score_plus": round(y_plus, 5), "score_minus": round(y_minus, 5),
                "theta": {p.name: p.clamp(t) for p, t in zip(params, theta)},
                "plus": dict(zip((p.name for p in params), plus)),
                "minus": dict(zip((p.name for p in params), minus)),
                "seed": args.seed,
            }
            out.write(json.dumps(row, sort_keys=True) + "\n")
            out.flush()
            print(json.dumps(row, sort_keys=True), flush=True)
    print("SPSA complete. Treat the result as a candidate; validate with a separate paired SPRT.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
