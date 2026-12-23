#!/usr/bin/env python3
"""Generate result-labelled Shadowbot 4.0 self-play JSONL; no external teachers."""
from __future__ import annotations
import argparse, json
from pathlib import Path
import chess
import chess.engine


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--engine", required=True, help="Path to the Shadowbot 4 UCI executable")
    ap.add_argument("--output", default="training/selfplay/shadowbot4-selfplay.jsonl")
    ap.add_argument("--games", type=int, default=24)
    ap.add_argument("--depth", type=int, default=2)
    ap.add_argument("--max-plies", type=int, default=100)
    args = ap.parse_args()
    if args.games < 2 or args.depth < 1 or args.max_plies < 10:
        ap.error("games >= 2, depth >= 1 and max-plies >= 10 are required")
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with chess.engine.SimpleEngine.popen_uci(args.engine) as engine, out.open("w", encoding="utf-8") as stream:
        engine.configure({"Threads": 1, "Hash": 32})
        for number in range(args.games):
            board = chess.Board()
            positions = []
            game_id = f"shadowbot4-selfplay-{number + 1:06d}"
            for _ in range(args.max_plies):
                if board.is_game_over(claim_draw=True):
                    break
                positions.append(board.fen())
                result = engine.play(board, chess.engine.Limit(depth=args.depth))
                if result.move is None or result.move not in board.legal_moves:
                    raise RuntimeError(f"Shadowbot returned no legal move in {game_id}")
                board.push(result.move)
            outcome = board.outcome(claim_draw=True)
            # Never invent a draw for a game that merely hit the ply cap.
            # Unfinished games are excluded from result-labelled training.
            if outcome is None:
                print(f"{game_id}: unfinished after {len(positions)} plies; excluded", flush=True)
                continue
            white_result = 0 if outcome.winner is None else (1 if outcome.winner == chess.WHITE else -1)
            split = "validation" if number % 5 == 0 else "train"
            for fen in positions:
                row = {"source": "shadowbot4-selfplay", "game_id": game_id,
                       "fen": fen, "result": white_result, "split": split}
                stream.write(json.dumps(row, separators=(",", ":")) + "\n")
            stream.flush()
            print(f"{game_id}: plies={len(positions)} result={white_result} split={split}", flush=True)
    print(f"Wrote result-only self-play dataset: {out}", flush=True)


if __name__ == "__main__":
    main()
