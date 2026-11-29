"""Persistent outcome-based move learning for Shadowbot.

A learned move is only reused after repeated successful examples. The data
lives under SHADOWBOT_LEARNING_DIR (mount a Railway Volume there to persist it).
"""
import json
import logging
import os
import tempfile
import threading
from pathlib import Path

LOG = logging.getLogger("shadowbot.learning")
DATA_DIR = Path(os.environ.get("SHADOWBOT_LEARNING_DIR", "/data/shadowbot-learning"))
DATA_FILE = DATA_DIR / "move-results.json"
_LOCK = threading.Lock()
_MIN_GAMES = max(2, int(os.environ.get("SHADOWBOT_LEARNING_MIN_GAMES", "3")))


def _load():
    try:
        with DATA_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        LOG.exception("Could not read learning data; starting with an empty in-memory set")
        return {}


def _save(data):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="learning-", suffix=".tmp", dir=str(DATA_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_name, DATA_FILE)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def _position_key(fen):
    # Ignore move counters so the same chess position can learn across games.
    return " ".join(fen.split()[:4])


def suggest_move(board):
    """Return a proven, legal move for this position, otherwise None."""
    key = _position_key(board.fen())
    with _LOCK:
        data = _load()
    entries = data.get(key, {})
    candidates = []
    for uci, stats in entries.items():
        games = int(stats.get("w", 0)) + int(stats.get("d", 0)) + int(stats.get("l", 0))
        if games < _MIN_GAMES:
            continue
        score = (int(stats.get("w", 0)) + 0.5 * int(stats.get("d", 0))) / games
        candidates.append((score, games, uci))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    best_score, _, best_uci = candidates[0]
    if best_score < 0.55:
        return None
    try:
        import chess
        move = chess.Move.from_uci(best_uci)
        return move if move in board.legal_moves else None
    except (ValueError, TypeError):
        return None


def record_game(positions, result):
    """Add the bot's move choices from one finished game to persistent stats."""
    if result not in ("win", "draw", "loss") or not positions:
        return
    field = {"win": "w", "draw": "d", "loss": "l"}[result]
    with _LOCK:
        data = _load()
        for fen, uci in positions:
            key = _position_key(fen)
            moves = data.setdefault(key, {})
            stats = moves.setdefault(uci, {"w": 0, "d": 0, "l": 0})
            stats[field] = int(stats.get(field, 0)) + 1
        _save(data)
    LOG.info("Learning updated from completed game: result=%s bot_moves=%d positions=%d",
             result, len(positions), len(data))
