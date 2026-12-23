#!/usr/bin/env python3
"""Generate result-labelled Shadowbot 4.0 self-play JSONL; no external teachers."""
from __future__ import annotations
import argparse, json, random
from pathlib import Path
import chess
import chess.engine


def apply_random_opening(board: chess.Board, rng: random.Random,
                         min_plies: int = 4, max_plies: int = 10) -> int:
    """Play a reproducible random legal opening to diversify self-play positions."""
    if min_plies < 0 or max_plies < min_plies:
        raise ValueError("invalid random opening ply range")
    target = rng.randint(min_plies, max_plies)
    played = 0
    for _ in range(target):
        if board.is_game_over(claim_draw=False):
            break
        board.push(rng.choice(list(board.legal_moves)))
        played += 1
    return played


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--engine", required=True, help="Path to the Shadowbot 4 UCI executable")
    ap.add_argument("--output", default="training/selfplay/shadowbot4-selfplay.jsonl")
    ap.add_argument("--games", type=int, default=24)
    ap.add_argument("--depth", type=int, default=2)
    ap.add_argument("--max-plies", type=int, default=300)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--opening-min-plies", type=int, default=4)
    ap.add_argument("--opening-max-plies", type=int, default=10)
    args = ap.parse_args()
    if args.games < 2 or args.depth < 1 or args.max_plies < 10:
        ap.error("games >= 2, depth >= 1 and max-plies >= 10 are required")
    if args.opening_min_plies < 0 or args.opening_max_plies < args.opening_min_plies:
        ap.error("invalid random opening ply range")
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with chess.engine.SimpleEngine.popen_uci(args.engine) as engine, out.open("w", encoding="utf-8") as stream:
        engine.configure({"Threads": 1, "Hash": 32})
        rng = random.Random(args.seed)
        for number in range(args.games):
            board = chess.Board()
            positions = []
            game_id = f"shadowbot4-selfplay-{number + 1:06d}"
            opening_plies = apply_random_opening(
                board, rng, args.opening_min_plies, args.opening_max_plies
            )
            game_token = object()
            print(f"{game_id}: randomized opening={opening_plies} plies", flush=True)
            for _ in range(args.max_plies):
                if board.is_game_over(claim_draw=True):
                    break
                positions.append(board.fen())
                result = engine.play(board, chess.engine.Limit(depth=args.depth), game=game_token)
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
    print(f"Wrote diverse result-only self-play dataset: {out}", flush=True)


if __name__ == "__main__":
    main()
