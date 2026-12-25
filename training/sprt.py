#!/usr/bin/env python3
"""Trinomial W/D/L SPRT for paired engine-match results.

The logistic Elo model specifies the candidate's overall expected score.
A fixed draw rate is then split symmetrically between wins and losses.
This is a screening model: use identical openings, colors, time control and
hardware for both engines.
"""
from __future__ import annotations

import argparse
import math
import sys


def score_probability(elo: float) -> float:
    """Expected score (win + half draw) at the supplied Elo difference."""
    return 1.0 / (1.0 + 10.0 ** (-elo / 400.0))


def _outcome_probabilities(elo: float, draw_rate: float) -> tuple[float, float, float]:
    score = score_probability(elo)
    win = score - draw_rate / 2.0
    loss = 1.0 - score - draw_rate / 2.0
    if win <= 0.0 or loss <= 0.0:
        raise ValueError(
            "draw_rate is infeasible for elo0/elo1; it must be below "
            "twice the smaller decisive-outcome score probability"
        )
    return win, draw_rate, loss


def sprt(wins: int, draws: int, losses: int, elo0: float = 0.0,
         elo1: float = 5.0, alpha: float = 0.05, beta: float = 0.05,
         draw_rate: float = 0.60) -> tuple[float, str]:
    counts = (wins, draws, losses)
    if any(not isinstance(n, int) or isinstance(n, bool) or n < 0 for n in counts):
        raise ValueError("W/D/L counts must be non-negative integers")
    if sum(counts) == 0:
        raise ValueError("W/D/L counts must contain at least one game")
    if not all(math.isfinite(x) for x in (elo0, elo1, alpha, beta, draw_rate)):
        raise ValueError("all numeric parameters must be finite")
    if not (0.0 < alpha < 1.0 and 0.0 < beta < 1.0):
        raise ValueError("alpha and beta must be in (0,1)")
    if not (0.0 <= draw_rate < 1.0):
        raise ValueError("draw_rate must be in [0,1)")
    if elo0 >= elo1:
        raise ValueError("elo0 must be lower than elo1")

    p0 = _outcome_probabilities(elo0, draw_rate)
    p1 = _outcome_probabilities(elo1, draw_rate)
    llr = (
        wins * math.log(p1[0] / p0[0])
        + draws * math.log(p1[1] / p0[1])
        + losses * math.log(p1[2] / p0[2])
    )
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
