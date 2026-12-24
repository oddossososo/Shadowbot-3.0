#!/usr/bin/env python3
"""Estimate Shadowbot Elo from paired games against calibrated Stockfish levels."""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import chess.pgn


def read_score(path: Path) -> tuple[int, int, int]:
    wins = draws = losses = 0
    with path.open(encoding="utf-8", errors="replace") as stream:
        while game := chess.pgn.read_game(stream):
            result = game.headers.get("Result")
            white = game.headers.get("White", "").lower()
            black = game.headers.get("Black", "").lower()
            if result not in {"1-0", "0-1", "1/2-1/2"}:
                continue
            # Cute Chess alternates colours; score Shadowbot irrespective of colour.
            if "shadowbot" in white:
                score = 1.0 if result == "1-0" else 0.5 if result == "1/2-1/2" else 0.0
            elif "shadowbot" in black:
                score = 1.0 if result == "0-1" else 0.5 if result == "1/2-1/2" else 0.0
            else:
                continue
            if score == 1.0:
                wins += 1
            elif score == 0.5:
                draws += 1
            else:
                losses += 1
    return wins, draws, losses


def fit(levels: list[tuple[int, int, int, int]]) -> tuple[float, float]:
    # Elo logistic model, maximum likelihood; score is treated as fractional
    # Bernoulli evidence, with draws contributing half a point.
    def ll(rating: float) -> float:
        total = 0.0
        for opponent, wins, draws, losses in levels:
            p = 1.0 / (1.0 + 10.0 ** ((opponent - rating) / 400.0))
            p = min(1.0 - 1e-12, max(1e-12, p))
            total += (wins + draws * 0.5) * math.log(p)
            total += (losses + draws * 0.5) * math.log(1.0 - p)
        return total

    lo, hi = 800.0, 3600.0
    for _ in range(160):
        a = lo + (hi - lo) / 3.0
        b = hi - (hi - lo) / 3.0
        if ll(a) < ll(b):
            lo = a
        else:
            hi = b
    rating = (lo + hi) / 2.0
    info = 0.0
    k = math.log(10.0) / 400.0
    for opponent, wins, draws, losses in levels:
        n = wins + draws + losses
        p = 1.0 / (1.0 + 10.0 ** ((opponent - rating) / 400.0))
        info += n * p * (1.0 - p) * k * k
    se = math.sqrt(1.0 / info) if info > 0 else float("inf")
    return rating, 1.96 * se


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("benchmark-results"))
    parser.add_argument("--levels", default="2200,2400,2600")
    parser.add_argument("--json-output", type=Path, help="Also write a machine-readable benchmark report.")
    args = parser.parse_args()
    levels = []
    per_level = []
    for opponent in map(int, args.levels.split(",")):
        path = args.results / f"shadowbot-vs-stockfish-{opponent}.pgn"
        if not path.is_file():
            print(f"Missing match file: {path}", file=sys.stderr)
            return 2
        wins, draws, losses = read_score(path)
        games = wins + draws + losses
        if games < 20:
            print(f"Insufficient games vs {opponent}: {games}; need at least 20.", file=sys.stderr)
            return 2
        levels.append((opponent, wins, draws, losses))
        per_level.append({"opponent_elo": opponent, "wins": wins, "draws": draws, "losses": losses, "games": games, "score_pct": round(100 * (wins + 0.5 * draws) / games, 2)})
        print(f"Stockfish {opponent}: {wins}W {draws}D {losses}L / {games} "
              f"(score {(wins + 0.5 * draws) / games:.1%})")
    rating, margin = fit(levels)
    print(f"\nEstimated Shadowbot Elo: {rating:.0f} ± {margin:.0f} (approx. 95% interval)")
    print("This is a calibrated estimate for this time control and test setup, not an official rating.")
    if args.json_output:
        args.json_output.parent.mkdir(parents=True, exist_ok=True)
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "engine": "Shadowbot",
            "estimated_elo": round(rating, 2),
            "confidence_95_margin": round(margin, 2),
            "confidence_95_low": round(rating - margin, 2),
            "confidence_95_high": round(rating + margin, 2),
            "levels": per_level,
            "minimum_games_per_level": 20,
            "method": "maximum-likelihood logistic Elo fit; approximate 95% interval",
        }
        args.json_output.write_text(json.dumps(report, indent=2) + "\\n", encoding="utf-8")
        print(f"JSON report: {args.json_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
