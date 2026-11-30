"""Outcome-based move learning, mirrored to GitHub Pages.

Set SHADOWBOT_GITHUB_TOKEN in Railway to a token with Contents: Read and write.
The public Pages copy is refreshed whenever a completed game is recorded.
"""
import base64
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path

import requests

LOG = logging.getLogger("shadowbot.learning")
DATA_DIR = Path(os.environ.get("SHADOWBOT_LEARNING_DIR", "/data/shadowbot-learning"))
DATA_FILE = DATA_DIR / "move-results.json"
_LOCK = threading.Lock()
_MIN_GAMES = max(2, int(os.environ.get("SHADOWBOT_LEARNING_MIN_GAMES", "3")))
REPO = os.environ.get("SHADOWBOT_MEMORY_REPO", "oddossososo/Shadowbot-3.0")
REPO_PATH = os.environ.get("SHADOWBOT_MEMORY_PATH", "docs/memory/move-results.json")
GITHUB_TOKEN = os.environ.get("SHADOWBOT_GITHUB_TOKEN", "").strip()
PAGES_URL = os.environ.get(
    "SHADOWBOT_PAGES_MEMORY_URL",
    "https://oddossososo.github.io/Shadowbot-3.0/memory/move-results.json",
)
_HTTP = requests.Session()
_REMOTE_LOADED = False


def _empty():
    return {}


def _read_pages():
    try:
        response = _HTTP.get(PAGES_URL, params={"v": str(int(time.time()))}, timeout=(5, 15))
        response.raise_for_status()
        value = response.json()
        return value if isinstance(value, dict) else None
    except (requests.RequestException, ValueError):
        LOG.warning("Could not load published Pages learning memory", exc_info=True)
        return None


def _load():
    global _REMOTE_LOADED
    try:
        with DATA_FILE.open("r", encoding="utf-8") as f:
            local = json.load(f)
        local = local if isinstance(local, dict) else _empty()
    except FileNotFoundError:
        local = _empty()
    except (OSError, ValueError):
        LOG.exception("Could not read local learning data")
        local = _empty()

    if not _REMOTE_LOADED:
        remote = _read_pages()
        _REMOTE_LOADED = True
        if remote is not None:
            # Pages is the shared source of truth across restarts/instances.
            local = remote
            _write_local(local)
            LOG.info("Loaded shared learning memory from GitHub Pages (%d positions)", len(local))
    return local


def _write_local(data):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="learning-", suffix=".tmp", dir=str(DATA_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"), sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_name, DATA_FILE)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def _publish(data):
    if not GITHUB_TOKEN:
        LOG.warning("Learning saved locally but not published: set SHADOWBOT_GITHUB_TOKEN in Railway")
        return False
    url = f"https://api.github.com/repos/{REPO}/contents/{REPO_PATH}"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    payload = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
    for attempt in range(3):
        try:
            current = _HTTP.get(url, headers=headers, timeout=(5, 20))
            if current.status_code not in (200, 404):
                current.raise_for_status()
            body = {
                "message": "Update Shadowbot learned move memory",
                "content": base64.b64encode(payload).decode("ascii"),
                "branch": "main",
            }
            if current.status_code == 200:
                body["sha"] = current.json()["sha"]
            saved = _HTTP.put(url, headers=headers, json=body, timeout=(5, 30))
            if saved.status_code in (409, 422) and attempt < 2:
                time.sleep(1 + attempt)
                continue
            saved.raise_for_status()
            LOG.info("Published learning memory to GitHub; Pages will refresh on the next deployment")
            return True
        except (requests.RequestException, ValueError, KeyError):
            LOG.exception("Could not publish learning memory to GitHub")
            return False
    return False


def suggest_move(board):
    """Return a proven legal move, used only among available opening-book moves.

    This learned preference never overrides Stockfish during normal play.
    """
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


def _position_key(fen):
    return " ".join(fen.split()[:4])


def record_game(positions, result):
    """Add one finished game's move choices and publish the shared memory."""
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
        _write_local(data)
        _publish(data)
    LOG.info("Learning updated: result=%s bot_moves=%d positions=%d",
             result, len(positions), len(data))
