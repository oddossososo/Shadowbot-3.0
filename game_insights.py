"""Post-game learning and opponent insights for Shadowbot 4.0.

All persistent writes are atomic. Analysis is deliberately post-game so it
cannot delay a live move or change the legality/search core.
"""
from __future__ import annotations
import json
import logging
import os
import tempfile
import threading
from pathlib import Path

LOG = logging.getLogger("shadowbot.insights")
PATH = Path(os.environ.get("SHADOWBOT_INSIGHTS_PATH", "training/memory/game-insights.json"))
LOCK = threading.Lock()


def adaptive_time_limit_ms(board, state, overhead_ms=200):
    """Allocate more time in complex positions while protecting low clocks."""
    key = "wtime" if board.turn else "btime"
    inc_key = "winc" if board.turn else "binc"
    remaining = max(0, int(state.get(key, 30000) or 0))
    increment = max(0, int(state.get(inc_key, 0) or 0))
    if remaining <= 0:
        return 50
    pieces = len(board.piece_map())
    legal_count = sum(1 for _ in board.legal_moves)
    complexity = 1.0
    if board.is_check():
        complexity *= 1.7
    if legal_count >= 35:
        complexity *= 1.25
    elif legal_count <= 8:
        complexity *= 1.15
    if pieces <= 12:
        complexity *= 1.2
    # Spend a conservative fraction of the clock, with increment replenishment.
    reserve = max(250, int(remaining * 0.08))
    usable = max(50, remaining - reserve - max(0, int(overhead_ms)))
    base = (remaining + increment * 18) / 32.0
    budget = int(min(5000, usable, max(100, base * complexity)))
    return max(50, budget)


def _read():
    try:
        value = json.loads(PATH.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data):
    PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=PATH.name + "-", suffix=".tmp", dir=str(PATH.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, sort_keys=True, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, PATH)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


def _bucket(data, section, key):
    return data.setdefault(section, {}).setdefault(key, {
        "games": 0, "wins": 0, "draws": 0, "losses": 0
    })


def record_game_insights(opponent, result, speed, opening, opponent_moves,
                         ply_count, tactical_drops=None):
    """Persist loss analysis, opening outcomes, and opponent-style aggregates."""
    result = result if result in ("win", "draw", "loss") else "draw"
    tactical_drops = tactical_drops or []
    with LOCK:
        data = _read()
        overall = data.setdefault("summary", {"games": 0, "wins": 0, "draws": 0, "losses": 0})
        opening_row = _bucket(data, "openings", opening or "unknown")
        opponent_row = _bucket(data, "opponents", (opponent or "unknown").casefold())
        result_field = {"win": "wins", "draw": "draws", "loss": "losses"}[result]
        for row in (overall, opening_row, opponent_row):
            row["games"] = int(row.get("games", 0)) + 1
            row[result_field] = int(row.get(result_field, 0)) + 1
        opponent_row["speed"] = speed or "unknown"
        opponent_row["plies_seen"] = int(opponent_row.get("plies_seen", 0)) + int(ply_count)
        style = opponent_row.setdefault("style", {"captures": 0, "checks": 0, "castles": 0, "moves": 0})
        for move in opponent_moves:
            style["moves"] += 1
            style["captures"] += int(bool(move.get("capture")))
            style["checks"] += int(bool(move.get("check")))
            style["castles"] += int(bool(move.get("castle")))
        analysis = data.setdefault("loss_analysis", {"games_analysed": 0, "tactical_drops": []})
        analysis["games_analysed"] += 1
        for item in tactical_drops[:12]:
            analysis["tactical_drops"].append({
                "opponent": opponent or "unknown",
                "opening": opening or "unknown",
                "ply": int(item.get("ply", 0)),
                "drop_cp": int(item.get("drop_cp", 0)),
                "move": str(item.get("move", "")),
            })
        analysis["tactical_drops"] = analysis["tactical_drops"][-200:]
        _write(data)
    LOG.info("Post-game insights saved: opponent=%s result=%s opening=%s tactical_drops=%d",
             opponent, result, opening, len(tactical_drops))


def opening_key(board, max_plies=10):
    """Stable SAN prefix used to group opening results."""
    copy = board.root()
    sans = []
    for move in board.move_stack[:max_plies]:
        sans.append(copy.san(move))
        copy.push(move)
    return " ".join(sans) if sans else "unclassified"


def detect_tactical_drops(engine, positions, bot_color, depth=4, threshold_cp=180):
    """Post-game eval audit; report bot moves that worsened its eval sharply."""
    found = []
    for ply, before, move_uci, after in positions[:80]:
        try:
            before_info = engine.analyse(before, __import__("chess").engine.Limit(depth=depth))
            after_info = engine.analyse(after, __import__("chess").engine.Limit(depth=depth))
            before_cp = before_info["score"].pov(bot_color).score(mate_score=100000)
            after_cp = after_info["score"].pov(bot_color).score(mate_score=100000)
            if before_cp is None or after_cp is None:
                continue
            drop = int(before_cp - after_cp)
            if drop >= threshold_cp:
                found.append({"ply": int(ply), "move": move_uci, "drop_cp": drop})
        except Exception:
            LOG.exception("Post-game tactical audit failed at ply %s", ply)
            break
    return found
