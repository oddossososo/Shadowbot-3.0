#!/usr/bin/env python3
"""Rebuild Shadowbot move learning from its latest public Lichess games.

Uses the existing LICHESS_TOKEN GitHub Actions secret only to identify the
bot account. It does not need a Railway token or write access to Lichess.
"""
import io
import json
import os
import tempfile
from pathlib import Path

import chess
import chess.pgn
import requests

API = "https://lichess.org"
TOKEN = os.environ["LICHESS_TOKEN"].strip()
OUTPUT = Path("docs/memory/move-results.json")
MAX_GAMES = 300  # Includes recent Lichess games; self-play is merged separately below.


# UPDATED: Scheduled Pages exports are written atomically too.
def atomic_json_write(path, value, pretty=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + "-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            if pretty:
                json.dump(value, stream, indent=2, sort_keys=True)
            else:
                json.dump(value, stream, separators=(",", ":"), sort_keys=True)
            stream.write("\\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def main():
    if not TOKEN:
        raise SystemExit("LICHESS_TOKEN secret is empty")

    headers = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json"}
    account_response = requests.get(f"{API}/api/account", headers=headers, timeout=30)
    account_response.raise_for_status()
    account = account_response.json()
    username = account["username"]
    bot_id = account["id"].casefold()

    pgn_response = requests.get(
        f"{API}/api/games/user/{username}",
        params={"max": MAX_GAMES, "moves": "true", "tags": "true"},
        headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/x-chess-pgn"},
        timeout=90,
    )
    pgn_response.raise_for_status()

    memory = {}
    games_seen = 0
    games_used = 0
    positions_added = 0

    stream = io.StringIO(pgn_response.text)
    while True:
        game = chess.pgn.read_game(stream)
        if game is None:
            break
        games_seen += 1

        white = game.headers.get("White", "").casefold()
        black = game.headers.get("Black", "").casefold()
        if white == bot_id:
            bot_color = chess.WHITE
        elif black == bot_id:
            bot_color = chess.BLACK
        else:
            continue

        result = game.headers.get("Result", "*")
        if result == "1/2-1/2":
            outcome = "d"
        elif result == "1-0":
            outcome = "w" if bot_color == chess.WHITE else "l"
        elif result == "0-1":
            outcome = "l" if bot_color == chess.WHITE else "w"
        else:
            continue

        board = game.board()
        game_positions = []
        for move in game.mainline_moves():
            if board.turn == bot_color and move in board.legal_moves:
                game_positions.append(( " ".join(board.fen().split()[:4]), move.uci()))
            board.push(move)

        if not game_positions:
            continue

        for key, uci in game_positions:
            moves = memory.setdefault(key, {})
            stats = moves.setdefault(uci, {"w": 0, "d": 0, "l": 0})
            stats[outcome] += 1
            positions_added += 1
        games_used += 1

    # Merge the independently persisted self-play memory after rebuilding
    # Lichess statistics, so each scheduled sync never double-counts Lichess games.
    selfplay_path = Path("docs/memory/selfplay-results.json")
    selfplay_positions = 0
    selfplay_moves = 0
    if selfplay_path.is_file():
        try:
            selfplay = json.loads(selfplay_path.read_text(encoding="utf-8"))
            if isinstance(selfplay, dict):
                for key, move_map in selfplay.items():
                    if not isinstance(move_map, dict):
                        continue
                    for uci, stats in move_map.items():
                        if not isinstance(stats, dict):
                            continue
                        target = memory.setdefault(key, {}).setdefault(
                            uci, {"w": 0, "d": 0, "l": 0}
                        )
                        for field in ("w", "d", "l"):
                            amount = max(0, int(stats.get(field, 0)))
                            target[field] += amount
                            selfplay_moves += amount
                        selfplay_positions += 1
        except (OSError, ValueError, TypeError):
            raise SystemExit("Could not parse docs/memory/selfplay-results.json")

    # UPDATED: Replace the complete book only after the temp JSON is flushed.
    atomic_json_write(OUTPUT, memory)
    metadata = {
        "source": "Lichess games + Shadowbot idle self-play",
        "account": username,
        "games_seen": games_seen,
        "completed_games_used": games_used,
        "bot_moves_recorded": positions_added,
        "positions": len(memory),
        "selfplay_move_results": selfplay_moves,
        "selfplay_position_moves": selfplay_positions,
        "limit": MAX_GAMES,
    }
    # UPDATED: Metadata gets the same crash-safe write treatment.
    atomic_json_write("docs/memory/move-results-meta.json", metadata, pretty=True)
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
