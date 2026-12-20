#!/usr/bin/env python3
"""Summarise public PGN games by opponent without storing personal metadata.

Reports opponent W/D/L, recurring opening move sequences, and the opponent's
most frequent moves by ply. This is descriptive analysis, not a blunder detector.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import chess
import chess.pgn


def shadowbot_colour(game: chess.pgn.Game) -> chess.Color | None:
    white = game.headers.get("White", "").casefold()
    black = game.headers.get("Black", "").casefold()
    if "shadowbot" in white:
        return chess.WHITE
    if "shadowbot" in black:
        return chess.BLACK
    return None


def analyse(paths: list[Path], opening_plies: int = 10) -> dict:
    opponents: dict[str, dict] = {}
    for path in paths:
        with path.open(encoding="utf-8", errors="replace") as stream:
            while game := chess.pgn.read_game(stream):
                bot_colour = shadowbot_colour(game)
                result = game.headers.get("Result")
                if bot_colour is None or result not in {"1-0", "0-1", "1/2-1/2"}:
                    continue
                opponent = game.headers.get("Black" if bot_colour else "White", "Unknown").strip() or "Unknown"
                row = opponents.setdefault(opponent, {
                    "games": 0, "wins": 0, "draws": 0, "losses": 0,
                    "openings": Counter(), "moves_by_ply": defaultdict(Counter),
                })
                row["games"] += 1
                bot_won = (result == "1-0" and bot_colour == chess.WHITE) or (result == "0-1" and bot_colour == chess.BLACK)
                if result == "1/2-1/2":
                    row["draws"] += 1
                elif bot_won:
                    row["wins"] += 1
                else:
                    row["losses"] += 1

                board = game.board()
                opening = []
                for ply, move in enumerate(game.mainline_moves()):
                    san = board.san(move)
                    if ply < opening_plies:
                        opening.append(move.uci())
                    if board.turn != bot_colour:
                        row["moves_by_ply"][str(ply + 1)][san] += 1
                    board.push(move)
                if opening:
                    row["openings"][" ".join(opening)] += 1

    report = {"games_analysed": sum(v["games"] for v in opponents.values()), "opponents": {}}
    for name, row in sorted(opponents.items()):
        games = row["games"]
        report["opponents"][name] = {
            "games": games, "wins": row["wins"], "draws": row["draws"], "losses": row["losses"],
            "score_pct": round(100 * (row["wins"] + 0.5 * row["draws"]) / games, 1),
            "common_openings": [
                {"uci_prefix": seq, "games": count}
                for seq, count in row["openings"].most_common(5)
            ],
            "frequent_moves_by_ply": {
                ply: [{"san": san, "games": count} for san, count in moves.most_common(3)]
                for ply, moves in sorted(row["moves_by_ply"].items(), key=lambda item: int(item[0]))
            },
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pgn", nargs="+", type=Path, help="PGN file(s) to analyse")
    parser.add_argument("--opening-plies", type=int, default=10)
    parser.add_argument("--output", type=Path, default=Path("opponent-report.json"))
    args = parser.parse_args()
    if not 1 <= args.opening_plies <= 40:
        parser.error("--opening-plies must be between 1 and 40")
    missing = [str(path) for path in args.pgn if not path.is_file()]
    if missing:
        parser.error("missing PGN file(s): " + ", ".join(missing))
    report = analyse(args.pgn, args.opening_plies)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Analysed {report['games_analysed']} completed games against {len(report['opponents'])} opponents.")
    print(f"Report: {args.output}")
    for name, row in report["opponents"].items():
        print(f"{name}: {row['wins']}W {row['draws']}D {row['losses']}L ({row['score_pct']:.1f}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
