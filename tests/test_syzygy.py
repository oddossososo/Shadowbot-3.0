#!/usr/bin/env python3
"""Cross-check Shadowbot/Fathom against python-chess and the Lichess Syzygy API."""
import argparse
import time
import subprocess
from pathlib import Path

import chess
import chess.engine
import chess.syzygy
import requests

POSITIONS = [
    ("Lucena rook-and-pawn win", "1K6/1P1k4/8/8/8/8/r7/2R5 w - - 0 1", 1),
    ("Philidor rook-and-pawn draw", "4k3/R7/1r6/4PK2/8/8/8/8 b - - 0 1", 0),
    ("KBN versus king", "k7/8/2K1B3/8/8/8/8/2N5 w - - 0 1", 1),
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
            inverse = {
                "win": "loss", "syzygy-win": "syzygy-loss", "maybe-win": "maybe-loss",
                "cursed-win": "blessed-loss", "draw": "draw",
                "blessed-loss": "cursed-win", "maybe-loss": "maybe-win",
                "syzygy-loss": "syzygy-win", "loss": "win",
            }
            expected_move_category = inverse.get(category)
            optimal_api_moves = {
                item.get("uci") for item in api.get("moves", [])
                if item.get("category") == expected_move_category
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


        # Remote-only 6- and 7-man examples exercise the API path used by bot.py.
        inverse = {
            "win": "loss", "syzygy-win": "syzygy-loss", "maybe-win": "maybe-loss",
            "cursed-win": "blessed-loss", "draw": "draw",
            "blessed-loss": "cursed-win", "maybe-loss": "maybe-win",
            "syzygy-loss": "syzygy-win", "loss": "win",
        }
        remote_positions = [
            ("six-piece remote lookup", "4k3/R7/1rN5/4PK2/8/8/8/8 b - - 0 1"),
            ("seven-piece remote lookup", "4k3/R6p/1rN5/4PK2/8/8/8/8 b - - 0 1"),
        ]
        for label, fen in remote_positions:
            board = chess.Board(fen)
            if not board.is_valid():
                raise AssertionError(f"{label}: invalid test FEN")
            api = lichess_tablebase(fen)
            expected_category = inverse.get(api.get("category"))
            best_moves = [item for item in api.get("moves", [])
                          if item.get("category") == expected_category]
            if not best_moves:
                raise AssertionError(f"{label}: API did not return an optimal move category")
            api_move = chess.Move.from_uci(best_moves[0]["uci"])
            if api_move not in board.legal_moves:
                raise AssertionError(f"{label}: API returned illegal move {api_move.uci()}")
            print(f"PASS {label}: category={api.get('category')}, move={api_move.uci()}")
            time.sleep(3)

        # Six men at the root are outside the local 5-man limit. One legal
        # capture reaches a five-man child during depth-2 search, proving
        # the C++ search-node WDL probe is active (not just root DTZ).
        six_man_fen = "4k3/R7/1rN5/4PK2/8/8/8/8 b - - 0 1"
        search_commands = "\n".join([
            "uci", "isready",
            "setoption name OwnBook value false",
            f"setoption name SyzygyPath value {tb_path}",
            "setoption name SyzygyProbeLimit value 5",
            "setoption name SyzygyProbeDepth value 1",
            "setoption name Syzygy50MoveRule value true",
            f"position fen {six_man_fen}",
            "go depth 2", "quit", ""
        ])
        search = subprocess.run([args.engine], input=search_commands, text=True,
                                capture_output=True, timeout=90, check=True)
        probe_lines = [line for line in search.stdout.splitlines()
                       if line.startswith("info string Syzygy WDL probes ")]
        if not probe_lines or int(probe_lines[-1].rsplit(" ", 1)[1]) <= 0:
            raise AssertionError("Six-man search did not invoke any local Fathom WDL probes")
        print("PASS in-search WDL: six-man root reached local five-man child probes")
    finally:
        engine.quit()
        tb.close()

if __name__ == "__main__":
    main()
