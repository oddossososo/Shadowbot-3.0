"""Low-latency Lichess Syzygy probing with strict legality and fallback safety."""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any
from urllib.parse import quote

import chess
import requests
from requests.adapters import HTTPAdapter

LOG = logging.getLogger("shadowbot.tablebase")
TABLEBASE_URL = "https://tablebase.lichess.ovh/standard"
REQUEST_TIMEOUT_SECONDS = 0.45
MIN_CLOCK_SECONDS = 1.5
MAX_PIECES = 7
CACHE_TTL_SECONDS = max(30, int(os.environ.get("SHADOWBOT_SYZYGY_CACHE_TTL", "3600")))
RATE_LIMIT_COOLDOWN_SECONDS = 30.0
_CACHE: dict[str, tuple[float, str | None]] = {}
_CACHE_LOCK = threading.Lock()
_COOLDOWN_UNTIL = 0.0

# Lichess categories describe the resulting position from the opponent's POV.
_OPPONENT_CATEGORY_RANK = {
    "loss": 0, "maybe-loss": 1, "blessed-loss": 2,
    "draw": 3, "cursed-win": 4, "maybe-win": 5, "win": 6,
}
_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "Shadowbot/4.0", "Accept": "application/json"})
_SESSION.mount("https://", HTTPAdapter(pool_connections=2, pool_maxsize=4, max_retries=0))


def _request_payload(fen: str) -> Any:
    # Keep the official /standard endpoint and encode the complete FEN as one query value.
    response = _SESSION.get(f"{TABLEBASE_URL}?fen={quote(fen, safe='')}",
                            timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        if response.status_code == 429:
            raise _RateLimited("Lichess Syzygy HTTP 429")
        response.raise_for_status()
        return response.json()
    finally:
        response.close()


class _RateLimited(Exception):
    pass


def _piece_count(board: chess.Board) -> int:
    return len(board.piece_map())


def _clock_seconds(board: chess.Board, state: dict[str, Any]) -> float:
    key = "wtime" if board.turn == chess.WHITE else "btime"
    try:
        return max(0.0, float(state.get(key, 0) or 0) / 1000.0)
    except (TypeError, ValueError):
        return 0.0


def _move_sort_key(item: dict[str, Any]) -> tuple[int, int, int, str]:
    category = str(item.get("category", "")).lower()
    rank = _OPPONENT_CATEGORY_RANK.get(category, 99)
    try:
        dtz = abs(int(item["dtz"])) if item.get("dtz") is not None else 10**9
    except (TypeError, ValueError):
        dtz = 10**9
    try:
        dtm = abs(int(item["dtm"])) if item.get("dtm") is not None else 10**9
    except (TypeError, ValueError):
        dtm = 10**9
    distance = dtm if dtm != 10**9 else dtz
    return rank, (distance if rank <= 2 else -distance if rank >= 4 else (0 if dtz == 0 else dtz)), dtz, str(item.get("uci", ""))


def get_online_tablebase_move(board: chess.Board, state: dict[str, Any] | None = None) -> chess.Move | None:
    """Return a legal tablebase move, otherwise None for immediate local-engine fallback."""
    global _COOLDOWN_UNTIL
    state = state or {}
    if not 3 <= _piece_count(board) <= MAX_PIECES:
        return None
    if _clock_seconds(board, state) <= MIN_CLOCK_SECONDS:
        return None

    now = time.monotonic()
    with _CACHE_LOCK:
        if now < _COOLDOWN_UNTIL:
            return None
        cached = _CACHE.get(board.fen())
        if cached and now - cached[0] < CACHE_TTL_SECONDS:
            try:
                move = chess.Move.from_uci(cached[1]) if cached[1] else None
                return move if move is not None and board.is_legal(move) else None
            except (ValueError, chess.InvalidMoveError):
                return None

    try:
        payload = _request_payload(board.fen())
        if not isinstance(payload, dict) or not isinstance(payload.get("moves"), list):
            return None
        items = [item for item in payload["moves"] if isinstance(item, dict)]
        if not items:
            return None

        candidates: list[tuple[tuple[int, int, int, str], chess.Move, dict[str, Any]]] = []
        for item in items:
            uci = item.get("uci")
            if not isinstance(uci, str) or str(item.get("category", "")).lower() not in _OPPONENT_CATEGORY_RANK:
                continue
            try:
                move = chess.Move.from_uci(uci)
            except (ValueError, chess.InvalidMoveError):
                continue
            if board.is_legal(move):
                candidates.append((_move_sort_key(item), move, item))
        if not candidates:
            return None
        candidates.sort(key=lambda row: row[0])

        # A DTZ win that crosses the 50-move threshold is unsafe. Let the
        # local engine decide rather than trusting a nominal tablebase win.
        best_item = candidates[0][2]
        try:
            dtz = abs(int(best_item["dtz"]))
        except (KeyError, TypeError, ValueError):
            dtz = 10**9
        if str(best_item.get("category", "")).lower() == "win" and dtz + board.halfmove_clock >= 100:
            return None

        selected = candidates[0][1]
        with _CACHE_LOCK:
            _CACHE[board.fen()] = (now, selected.uci())
            if len(_CACHE) > 5000:
                _CACHE.pop(min(_CACHE, key=lambda key: _CACHE[key][0]), None)
        return selected
    except _RateLimited as exc:
        with _CACHE_LOCK:
            _COOLDOWN_UNTIL = time.monotonic() + RATE_LIMIT_COOLDOWN_SECONDS
        LOG.info("%s; Syzygy disabled for 30 seconds", exc)
        return None
    except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
        LOG.info("Online Syzygy lookup failed (%s); falling back to C++ search", exc)
        return None
    except Exception:
        LOG.exception("Unexpected online Syzygy failure; falling back to C++ search")
        return None


def clear_tablebase_cache() -> None:
    """Clear cached results and cooldown for deterministic tests."""
    global _COOLDOWN_UNTIL
    with _CACHE_LOCK:
        _CACHE.clear()
        _COOLDOWN_UNTIL = 0.0
