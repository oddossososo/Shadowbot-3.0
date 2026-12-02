#!/usr/bin/env python3
"""Download completed games from Shadowbot and other Lichess BOT accounts."""
from __future__ import annotations
import argparse
from pathlib import Path
import io
import requests
import chess.pgn

API = "https://lichess.org/api"

def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--users", required=True, help="Comma-separated Lichess BOT usernames")
    p.add_argument("--output", default="teacher-games.pgn")
    p.add_argument("--max-games", type=int, default=200)
    args = p.parse_args()
    output = Path(args.output)
    total = 0
    session = requests.Session()
    session.headers.update({"User-Agent": "Shadowbot offline training data collector"})
    with output.open("w", encoding="utf-8") as dst:
        for raw in args.users.split(","):
            user = raw.strip()
            if not user:
                continue
            try:
                profile = session.get(f"{API}/user/{user}", timeout=20)
                if profile.status_code == 404:
                    print(f"SKIP {user}: account not found")
                    continue
                profile.raise_for_status()
                if profile.json().get("title") != "BOT":
                    print(f"SKIP {user}: account is not marked BOT")
                    continue
                response = session.get(
                    f"{API}/games/user/{user}",
                    params={"max": args.max_games, "moves": "true", "tags": "true",
                            "clocks": "false", "evals": "false"},
                    headers={"Accept": "application/x-chess-pgn"},
                    timeout=90,
                )
                response.raise_for_status()
                text = response.text.strip()
                if not text:
                    print(f"SKIP {user}: no exported games")
                    continue
                stream = io.StringIO(text)
                valid = 0
                while True:
                    game = chess.pgn.read_game(stream)
                    if game is None:
                        break
                    if game.errors or game.end().board().fullmove_number < 2:
                        continue
                    dst.write(str(game) + "\n\n")
                    valid += 1
                total += valid
                print(f"Collected {valid} games from BOT account {user}")
            except (requests.RequestException, ValueError) as exc:
                print(f"SKIP {user}: {exc}")
    if total == 0:
        output.unlink(missing_ok=True)
        raise SystemExit("No valid games collected. Check the BOT usernames and try again.")
    print(f"Total games collected: {total}; output={output}")

if __name__ == "__main__":
    main()
