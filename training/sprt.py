#!/usr/bin/env python3
"""Sequential Probability Ratio Test for paired chess-engine match totals.

Uses a trinomial W/D/L model with a fixed draw rate and logistic Elo-to-score
mapping. This is a screening tool; keep openings, colors, time control and
hardware identical between candidate and baseline.
"""
from __future__ import annotations
import argparse
import math
import sys


def score_probability(elo: float) -> float:
    return 1.0 / (1.0 + 10.0 ** (-elo / 400.0))


def sprt(wins: int, draws: int, losses: int, elo0: float = 0.0,
         elo1: float = 5.0, alpha: float = 0.05, beta: float = 0.05,
         draw_rate: float = 0.60) -> tuple[float, str]:
    if min(wins, draws, losses) < 0 or wins + draws + losses == 0:
        raise ValueError("W/D/L counts must be non-negative with at least one game")
    if not (0 < alpha < 1 and 0 < beta < 1 and 0 <= draw_rate < 1):
        raise ValueError("alpha/beta must be in (0,1), draw_rate in [0,1)")
    if elo0 >= elo1:
        raise ValueError("elo0 must be lower than elo1")

    def probs(elo: float) -> tuple[float, float, float]:
        score = score_probability(elo)
        return ((1.0 - draw_rate) * score, draw_rate,
                (1.0 - draw_rate) * (1.0 - score))

    p0, p1 = probs(elo0), probs(elo1)
    llr = (wins * math.log(p1[0] / p0[0])
           + draws * math.log(p1[1] / p0[1])
           + losses * math.log(p1[2] / p0[2]))
    upper = math.log((1.0 - beta) / alpha)
    lower = math.log(beta / (1.0 - alpha))
    verdict = "ACCEPT_H1" if llr >= upper else "REJECT_H1" if llr <= lower else "CONTINUE"
    return llr, verdict


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wins", type=int, required=True)
    parser.add_argument("--draws", type=int, required=True)
    parser.add_argument("--losses", type=int, required=True)
    parser.add_argument("--elo0", type=float, default=0.0, help="null hypothesis Elo")
    parser.add_argument("--elo1", type=float, default=5.0, help="candidate hypothesis Elo")
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument("--beta", type=float, default=0.05)
    parser.add_argument("--draw-rate", type=float, default=0.60)
    args = parser.parse_args()
    try:
        llr, verdict = sprt(args.wins, args.draws, args.losses, args.elo0,
                            args.elo1, args.alpha, args.beta, args.draw_rate)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"games={args.wins + args.draws + args.losses} W/D/L={args.wins}/{args.draws}/{args.losses}")
    print(f"LLR={llr:.4f} verdict={verdict}")
    print("Interpretation: ACCEPT_H1 supports the candidate under this model; "
          "REJECT_H1 rejects it; CONTINUE is inconclusive.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
