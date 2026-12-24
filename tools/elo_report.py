#!/usr/bin/env python3
"""Summarise a paired Cute Chess PGN as an Elo estimate with a 95% CI."""
import argparse
import math
import sys
import chess.pgn

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pgn")
    ap.add_argument("--baseline-name", default="Baseline")
    args = ap.parse_args()
    scores, wins, draws, losses = [], 0, 0, 0
    with open(args.pgn, encoding="utf-8", errors="replace") as f:
        while game := chess.pgn.read_game(f):
            result = game.headers.get("Result", "*")
            if result not in ("1-0", "0-1", "1/2-1/2"):
                continue
            white, black = game.headers.get("White", ""), game.headers.get("Black", "")
            if args.baseline_name not in (white, black):
                raise SystemExit(f"Baseline engine missing from game headers: {white} vs {black}")
            baseline_white = white == args.baseline_name
            if result == "1/2-1/2":
                score = 0.5
                draws += 1
            else:
                baseline_won = (result == "1-0") == baseline_white
                score = 1.0 if baseline_won else 0.0
                if baseline_won:
                    wins += 1
                else:
                    losses += 1
            scores.append(score)
    n = len(scores)
    if n < 20:
        raise SystemExit(f"Only {n} completed games; refusing to publish an unreliable Elo check.")
    p = sum(scores) / n
    # Avoid infinite estimates for a short all-win/all-loss sample.
    p_safe = min(1 - 0.5 / n, max(0.5 / n, p))
    elo = 400 * math.log10(p_safe / (1 - p_safe))
    variance = sum((x - p) ** 2 for x in scores) / (n - 1)
    se_p = math.sqrt(variance / n)
    se_elo = (400 / math.log(10)) * se_p / (p_safe * (1 - p_safe))
    low, high = elo - 1.96 * se_elo, elo + 1.96 * se_elo
    print(f"Games: {n} (W-D-L from Baseline: {wins}-{draws}-{losses})")
    print(f"Baseline score: {100*p:.2f}%")
    print(f"Estimated Elo difference (Baseline vs EIP): {elo:+.1f}")
    print(f"Approximate 95% confidence interval: [{low:+.1f}, {high:+.1f}] Elo")
    print("Interpretation: positive favours Baseline; negative favours EIP.")
    if low > 0:
        print("Result: evidence favours Baseline in this sample.")
    elif high < 0:
        print("Result: evidence favours EIP in this sample.")
    else:
        print("Result: inconclusive; interval includes zero.")
    if n < 100:
        print("Caution: fewer than 100 games; treat this as an early signal, not a stable rating.")

if __name__ == "__main__":
    main()
