"""Low-latency online Lichess Syzygy tablebase probing (up to seven pieces)."""
from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
import threading
import time
from typing import Any

import chess
import requests
from requests.adapters import HTTPAdapter

LOG = logging.getLogger("shadowbot.tablebase")
TABLEBASE_URL = "https://tablebase.lichess.ovh/standard"
REQUEST_TIMEOUT_SECONDS = 0.15
MIN_CLOCK_MS = 1500
MAX_PIECES = 7
CACHE_TTL_SECONDS = max(30, int(os.environ.get("SHADOWBOT_SYZYGY_CACHE_TTL", "3600")))
_CACHE: dict[str, tuple[float, str | None]] = {}
_CACHE_LOCK = threading.Lock()

# Lichess move categories describe the resulting position from the opponent's
# perspective. Invert that perspective to rank outcomes for the moving side.
# Lower rank is better for the bot.
_OPPONENT_CATEGORY_RANK = {
    "loss": 0,          # opponent loses => bot wins
    "maybe-loss": 1,    # likely/uncertain win for bot
    "blessed-loss": 2,  # bot has a cursed win (50-move-rule draw possible)
    "draw": 3,
    "cursed-win": 4,    # bot has a blessed loss
    "maybe-win": 5,     # likely/uncertain loss for bot
    "win": 6,           # opponent wins => bot loses
}

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "Shadowbot 3.0 tablebase probe", "Accept": "application/json"})
_ADAPTER = HTTPAdapter(pool_connections=4, pool_maxsize=16, max_retries=0)
_SESSION.mount("https://", _ADAPTER)
_HTTP_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="shadowbot-tablebase")


def _request_payload(fen: str) -> Any:
    """Perform one pooled HTTP request on a bounded worker thread."""
    response = _SESSION.get(TABLEBASE_URL, params={"fen": fen},
                            timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        response.raise_for_status()
        return response.json()
    finally:
        response.close()


def _piece_count_from_fen(fen: str) -> int:
    placement = fen.split(" ", 1)[0]
    return sum(character.isalpha() for character in placement)


def _clock_ms(board: chess.Board, state: dict[str, Any]) -> int:
    key = "wtime" if board.turn == chess.WHITE else "btime"
    try:
        return max(0, int(state.get(key, 0) or 0))
    except (TypeError, ValueError):
        return 0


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

    # For decisive wins, zero a pawn/capture quickly; for decisive losses,
    # delay the inevitable. For draws, prefer an immediate zeroing move.
    if rank <= 2:
        distance = dtm if dtm != 10**9 else dtz
        distance_key = distance
    elif rank >= 4:
        distance = dtm if dtm != 10**9 else dtz
        distance_key = -distance
    else:  # draw (and unknown categories handled after known categories)
        distance_key = 0 if dtz == 0 else dtz
    return rank, distance_key, dtz, str(item.get("uci", ""))


def get_online_tablebase_move(board: chess.Board, state: dict[str, Any] | None = None) -> chess.Move | None:
    """Return a verified Syzygy move, or None for a seamless local-engine fallback."""
    state = state or {}
    fen = board.fen()
    if not 3 <= _piece_count_from_fen(fen) <= MAX_PIECES:
        return None

    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(fen)
        if cached and now - cached[0] < CACHE_TTL_SECONDS:
            if cached[1] is None:
                return None
            try:
                move = chess.Move.from_uci(cached[1])
                return move if move in board.legal_moves else None
            except (ValueError, chess.InvalidMoveError):
                return None

    # Do not even start a network request when the moving side is near flagging.
    if _clock_ms(board, state) < MIN_CLOCK_MS:
        return None

    try:
        # Future.result adds a wall-clock deadline around requests' connect/read
        # timeout, so a slow DNS/TLS/server path cannot hold up the move chooser.
        future = _HTTP_EXECUTOR.submit(_request_payload, fen)
        try:
            payload = future.result(timeout=REQUEST_TIMEOUT_SECONDS)
        except FutureTimeoutError:
            future.cancel()
            LOG.info("Online Syzygy exceeded the 150ms deadline; falling back to C++ search")
            return None
        if not isinstance(payload, dict):
            return None
        moves = payload.get("moves")
        if not isinstance(moves, list) or not moves:
            with _CACHE_LOCK:
                _CACHE[fen] = (now, None)
            return None

        candidates: list[tuple[tuple[int, int, int, str], chess.Move]] = []
        for item in moves:
            if (not isinstance(item, dict)
                    or not isinstance(item.get("uci"), str)
                    or str(item.get("category", "")).lower() not in _OPPONENT_CATEGORY_RANK):
                continue
            try:
                candidate = chess.Move.from_uci(item["uci"])
            except (ValueError, chess.InvalidMoveError):
                continue
            if candidate not in board.legal_moves:
                continue
            candidates.append((_move_sort_key(item), candidate))

        if not candidates:
            return None
        candidates.sort(key=lambda pair: pair[0])
        selected = candidates[0][1]
        with _CACHE_LOCK:
            _CACHE[fen] = (now, selected.uci())
            if len(_CACHE) > 5000:
                oldest = min(_CACHE, key=lambda key: _CACHE[key][0])
                _CACHE.pop(oldest, None)
        return selected
    except (requests.RequestException, ValueError, TypeError, KeyError) as exc:
        LOG.info("Online Syzygy lookup failed (%s); falling back to C++ search", exc)
        return None
    except Exception:
        # Covers malformed/unexpected JSON structures and adapter edge cases.
        LOG.exception("Unexpected online Syzygy failure; falling back to C++ search")
        return None


def clear_tablebase_cache() -> None:
    """Clear cached lookups; exposed for deterministic tests and maintenance."""
    with _CACHE_LOCK:
        _CACHE.clear()
