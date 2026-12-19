#!/usr/bin/env python3
"""Time-bounded headless self-play trainer for Shadowbot 3.0.

The existing C++ UCI engine remains the only chess search/evaluation engine.
Training updates the public aggregate and regenerates the verified live book.
"""
from __future__ import annotations

import json
import math
import os
import random
import tempfile
import time
from pathlib import Path

import chess
import chess.engine

ROOT = Path(__file__).resolve().parent
ENGINE_PATH = Path(os.environ.get("SHADOWBOT_ENGINE_PATH", ROOT / "build" / "shadowbot"))
RAW_PATH = ROOT / "docs" / "memory" / "move-results.json"
VERIFIED_PATH = ROOT / "docs" / "memory" / "verified-move-results.json"

# Keep this shorter than the Actions job timeout, leaving time to validate and commit.
TIME_BUDGET_SECONDS = min(150.0, max(10.0, float(os.environ.get("SHADOWBOT_TRAIN_SECONDS", "150"))))
MOVE_TIME_SECONDS = min(0.08, max(0.005, float(os.environ.get("SHADOWBOT_TRAIN_MOVE_TIME", "0.025"))))
MAX_PLIES = 120
OPENING_PLIES = 10
EPSILON = 0.12
UCB_C = math.sqrt(2.0)
MIN_VERIFIED_GAMES = 5
MAX_HASH_MB = 64


def position_key(board: chess.Board) -> str:
    """Four-field FEN; python-chess 'legal' omits non-capturable EP targets."""
    return " ".join(board.fen(en_passant="legal").split()[:4])


def read_memory(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError(f"{path} must contain a JSON object")
        return value
    except FileNotFoundError:
        return {}


def atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, separators=(",", ":"), sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def clean_stats(stats: object) -> dict[str, int]:
    if not isinstance(stats, dict):
        return {"w": 0, "d": 0, "l": 0}
    return {key: max(0, int(stats.get(key, 0))) for key in ("w", "d", "l")}


def choose_ucb_move(engine: chess.engine.SimpleEngine, board: chess.Board,
                    memory: dict, deadline: float) -> chess.Move | None:
    """Choose among the engine's strongest candidates using position-local UCB1."""
    legal_count = board.legal_moves.count()
    if legal_count == 0:
        return None
    multipv = min(5, legal_count)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    limit = chess.engine.Limit(time=min(MOVE_TIME_SECONDS, max(0.005, remaining / 4)))
    try:
        analyses = engine.analyse(board, limit, multipv=multipv)
    except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
        return None
    if isinstance(analyses, dict):
        analyses = [analyses]

    key = position_key(board)
    position = memory.get(key, {})
    if not isinstance(position, dict):
        position = {}
    total = sum(sum(clean_stats(s).values()) for s in position.values())
    candidates = []
    for info in analyses:
        move = info.get(" pv", info.get("pv", [None]))[0]
        if move is None or move not in board.legal_moves:
            continue
        stats = clean_stats(position.get(move.uci()))
        visits = stats["w"] + stats["d"] + stats["l"]
        # Side-to-move perspective is used for every stored move.
        reward = (stats["w"] + 0.5 * stats["d"]) / visits if visits else 0.5
        exploration = UCB_C * math.sqrt(math.log(max(1, total)) / visits) if visits else float("inf")
        score = info.get("score")
        engine_cp = score.pov(board.turn).score(mate_score=100000) if score else 0
        candidates.append((move, reward + exploration, engine_cp or 0))

    if not candidates:
        return None
    if random.random() < EPSILON:
        return random.choice(candidates)[0]
    # UCB1 first; engine evaluation breaks ties and guides wholly unseen positions.
    candidates.sort(key=lambda item: (item[1], item[2]), reverse=True)
    return candidates[0][0]


def play_one(engine: chess.engine.SimpleEngine, memory: dict, deadline: float):
    board = chess.Board()
    recorded: list[tuple[str, str, bool, int]] = []
    while not board.is_game_over(claim_draw=True) and len(board.move_stack) < MAX_PLIES:
        if time.monotonic() >= deadline:
            return None
        side_to_move = board.turn
        ply = len(board.move_stack)
        if ply < OPENING_PLIES:
            move = choose_ucb_move(engine, board, memory, deadline)
        else:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                result = engine.play(
                    board,
                    chess.engine.Limit(time=min(MOVE_TIME_SECONDS, max(0.005, remaining / 4)))
                )
                move = result.move
            except (chess.engine.EngineError, chess.engine.EngineTerminatedError):
                return None
        if move is None or move not in board.legal_moves:
            return None
        recorded.append((position_key(board), move.uci(), side_to_move, ply))
        board.push(move)

    if not board.is_game_over(claim_draw=True):
        return None
    outcome = board.outcome(claim_draw=True)
    if outcome is None or outcome.winner is None:
        result_for_white = "d"
    else:
        result_for_white = "w" if outcome.winner == chess.WHITE else "l"

    increments: dict[tuple[str, str], dict[str, int]] = {}
    depths: dict[str, int] = {}
    for key, uci, mover, ply in recorded:
        if result_for_white == "d":
            result = "d"
        elif (mover == chess.WHITE and result_for_white == "w") or (
            mover == chess.BLACK and result_for_white == "l"
        ):
            result = "w"
        else:
            result = "l"
        counts = increments.setdefault((key, uci), {"w": 0, "d": 0, "l": 0})
        counts[result] += 1
        depths[key] = max(depths.get(key, 0), ply)
    return increments, depths, len(board.move_stack), board.result(claim_draw=True)


def merge_results(memory: dict, completed_games: list[dict]) -> tuple[dict, int]:
    # Track ply depth for positions observed in this run. Historical four-field
    # keys do not retain fullmove clocks, so their original depth is unknowable.
    new_depths: dict[str, int] = {}
    for game in completed_games:
        for key, ply in game["depths"].items():
            new_depths[key] = max(new_depths.get(key, 0), ply)

    merged = {}
    for key, moves in memory.items():
        if not isinstance(moves, dict):
            continue
        clean_moves = {}
        for uci, raw in moves.items():
            stats = clean_stats(raw)
            visits = sum(stats.values())
            if visits == 0:
                continue
            if new_depths.get(key, 0) > 24 and visits == 1:
                continue
            clean_moves[uci] = stats
        if clean_moves:
            merged[key] = clean_moves

    for game in completed_games:
        for (key, uci), counts in game["increments"].items():
            stats = merged.setdefault(key, {}).setdefault(uci, {"w": 0, "d": 0, "l": 0})
            for result in ("w", "d", "l"):
                stats[result] += counts[result]

    # Prune newly-observed deep single-visit records after increments have merged.
    for key, ply in new_depths.items():
        if ply > 24 and key in merged:
            merged[key] = {
                uci: stats for uci, stats in merged[key].items()
                if sum(stats.values()) != 1
            }
            if not merged[key]:
                del merged[key]

    verified = {}
    for key, moves in merged.items():
        trusted = {
            uci: stats for uci, stats in moves.items()
            if sum(stats.values()) >= MIN_VERIFIED_GAMES
        }
        if trusted:
            verified[key] = trusted
    return merged, len(verified)


def main() -> int:
    if not ENGINE_PATH.is_file():
        raise SystemExit(f"Engine not found: {ENGINE_PATH}")
    memory = read_memory(RAW_PATH)
    deadline = time.monotonic() + TIME_BUDGET_SECONDS
    completed = []
    selection_memory = json.loads(json.dumps(memory))
    games = 0
    engine = chess.engine.SimpleEngine.popen_uci(str(ENGINE_PATH), timeout=10)
    try:
        options = {name.lower(): name for name in engine.options}
        config = {}
        if "hash" in options:
            config[options["hash"]] = MAX_HASH_MB
        if "ownbook" in options:
            config[options["ownbook"]] = False
        if "syzygypath" in options:
            config[options["syzygypath"]] = "<empty>"
        if config:
            engine.configure(config)

        while time.monotonic() < deadline:
            game = play_one(engine, memory, deadline)
            if game is None:
                break
            increments, depths, plies, result = game
            completed.append({
                "increments": increments,
                "depths": depths,
                "plies": plies,
                "result": result,
            })
            # Make earlier games in this same batch available to UCB1.
            for (key, uci), counts in increments.items():
                stats = selection_memory.setdefault(key, {}).setdefault(uci, {"w": 0, "d": 0, "l": 0})
                for outcome in ("w", "d", "l"):
                    stats[outcome] += counts[outcome]
            games += 1
    finally:
        try:
            engine.quit()
        except Exception:
            pass

    if completed:
        merged, verified_count = merge_results(memory, completed)
        verified = {
            key: {
                uci: stats for uci, stats in moves.items()
                if sum(stats.values()) >= MIN_VERIFIED_GAMES
            }
            for key, moves in merged.items()
        }
        verified = {key: moves for key, moves in verified.items() if moves}
        atomic_write(RAW_PATH, merged)
        atomic_write(VERIFIED_PATH, verified)
        print(f"Completed {games} games; raw positions={len(merged)}; verified positions={verified_count}")
    else:
        print("No complete games finished inside the training budget; memory unchanged.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
