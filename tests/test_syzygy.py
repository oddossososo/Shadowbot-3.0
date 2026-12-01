#!/usr/bin/env python3
"""Cross-check Shadowbot/Fathom against python-chess and the Lichess Syzygy API."""
import argparse
import time
from pathlib import Path

import chess
import chess.engine
import chess.syzygy
import requests

POSITIONS = [
    ("Lucena rook-and-pawn win", "1K6/1P1k4/8/8/8/8/r7/2R5 w - - 0 1", 1),
    ("Philidor rook-and-pawn draw", "4k3/R7/1r6/4PK2/8/8/8/8 b - - 0 1", 0),
    ("KBN versus king", "8/8/8/8/8/8/2K5/kBN5 w - - 0 1", 1),
]

def lichess_tablebase(fen):
    headers = {"User-Agent": "Shadowbot 3.0 tablebase verification"}
    url = "https://tablebase.lichess.ovh/standard"
    response = requests.get(url, params={"fen": fen}, headers=headers, timeout=(10, 30))
    if response.status_code == 429:
        print("Lichess API returned HTTP 429; waiting 60 seconds as required.")
        time.sleep(60)
        response = requests.get(url, params={"fen": fen}, headers=headers, timeout=(10, 30))
    response.raise_for_status()
    return response.json()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", required=True)
    parser.add_argument("--syzygy-path", required=True)
    args = parser.parse_args()
    tb_path = Path(args.syzygy_path).resolve()
    if not tb_path.is_dir():
        raise SystemExit(f"Syzygy directory missing: {tb_path}")

    tb = chess.syzygy.open_tablebase(str(tb_path))
    engine = chess.engine.SimpleEngine.popen_uci(args.engine, timeout=60)
    try:
        required = {"SyzygyPath", "SyzygyProbeLimit", "SyzygyProbeDepth", "Syzygy50MoveRule"}
        missing = required - set(engine.options)
        if missing:
            raise AssertionError(f"UCI options missing: {sorted(missing)}")
        engine.configure({
            "SyzygyPath": str(tb_path),
            "SyzygyProbeLimit": 5,
            "SyzygyProbeDepth": 1,
            "Syzygy50MoveRule": True,
        })

        for index, (label, fen, expected_wdl_sign) in enumerate(POSITIONS):
            board = chess.Board(fen)
            if not board.is_valid():
                raise AssertionError(f"{label}: invalid test FEN")
            local_wdl = tb.probe_wdl(board)
            if expected_wdl_sign == 1 and local_wdl <= 0:
                raise AssertionError(f"{label}: expected a theoretical win, got WDL {local_wdl}")
            if expected_wdl_sign == 0 and local_wdl != 0:
                raise AssertionError(f"{label}: expected a draw, got WDL {local_wdl}")

            # A root go must use Fathom's DTZ probe, not merely ordinary search.
            result = engine.play(board, chess.engine.Limit(depth=1))
            if result.move is None or result.move not in board.legal_moves:
                raise AssertionError(f"{label}: engine returned no legal move")
            child = board.copy()
            child.push(result.move)
            child_wdl = tb.probe_wdl(child)
            if local_wdl != -child_wdl:
                raise AssertionError(
                    f"{label}: Fathom root move {result.move.uci()} is not WDL-optimal "
                    f"(root={local_wdl}, child={child_wdl})"
                )

            # Ask Lichess independently. Compare the engine's move to the
            # API's set of moves preserving the API's exact root category.
            api = lichess_tablebase(fen)
            category = api.get("category")
            optimal_api_moves = {
                item.get("uci") for item in api.get("moves", [])
                if item.get("category") == category
            }
            if category in (None, "unknown") or result.move.uci() not in optimal_api_moves:
                raise AssertionError(
                    f"{label}: Fathom chose {result.move.uci()}, "
                    f"but Lichess category={category!r}, optimal moves={sorted(optimal_api_moves)}"
                )
            print(
                f"PASS {label}: WDL={local_wdl}, Fathom DTZ move={result.move.uci()}, "
                f"Lichess category={category}"
            )
            if index + 1 < len(POSITIONS):
                time.sleep(3)  # serialize and space requests to the public API

    finally:
        engine.quit()
        tb.close()

if __name__ == "__main__":
    main()
