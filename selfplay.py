"""Low-priority idle self-play for Shadowbot.

Runs only while no Lichess games are active. It uses asymmetric searches and
Polyglot-book opening prefixes to create realistic practice games without
changing the live move-selection pipeline.
"""
import logging
import os
import random
import threading
import time

import chess
import chess.engine
import chess.polyglot

from learning import record_selfplay_game

LOG = logging.getLogger("shadowbot.selfplay")
ENABLED = os.environ.get("SHADOWBOT_SELFPLAY", "1").strip().lower() not in {
    "0", "false", "no", "off"
}
IDLE_SECONDS = max(10, int(os.environ.get("SHADOWBOT_SELFPLAY_IDLE_SECONDS", "45")))
GAME_PAUSE = max(10, int(os.environ.get("SHADOWBOT_SELFPLAY_PAUSE_SECONDS", "60")))
MAX_PLIES = max(40, min(160, int(os.environ.get("SHADOWBOT_SELFPLAY_MAX_PLIES", "100"))))
# UPDATED: Deeper asymmetric idle searches; user overrides remain bounded at depth 10.
WHITE_DEPTH = max(1, min(10, int(os.environ.get("SHADOWBOT_SELFPLAY_WHITE_DEPTH", "6"))))
BLACK_DEPTH = max(1, min(10, int(os.environ.get("SHADOWBOT_SELFPLAY_BLACK_DEPTH", "5"))))
# UPDATED: Reuse the configured Polyglot opening book for realistic self-play starts.
BOOK_PATH = os.environ.get("SHADOWBOT_BOOK_PATH", os.environ.get("MARLIN_BOOK_PATH", "book.bin"))


def _busy(active, lock):
    with lock:
        return bool(active)


# UPDATED: Shallow engine-evaluation guard prevents obvious self-play blunders
# from reinforcing the shared FEN-to-WDL experience book.
SELFPLAY_QUALITY_DEPTH = max(2, min(6, int(os.environ.get("SHADOWBOT_SELFPLAY_QUALITY_DEPTH", "3"))))
SELFPLAY_MAX_EVAL_DROP = max(100, int(os.environ.get("SHADOWBOT_SELFPLAY_MAX_EVAL_DROP_CP", "300")))


def _move_is_quality(engine, board, move):
    try:
        before = engine.analyse(board, chess.engine.Limit(depth=SELFPLAY_QUALITY_DEPTH))
        after_board = board.copy()
        after_board.push(move)
        after = engine.analyse(after_board, chess.engine.Limit(depth=SELFPLAY_QUALITY_DEPTH))
        before_cp = before["score"].pov(board.turn).score(mate_score=100000)
        after_cp = after["score"].pov(board.turn).score(mate_score=100000)
        if before_cp is None or after_cp is None:
            return False
        drop = before_cp - after_cp
        if drop > SELFPLAY_MAX_EVAL_DROP:
            LOG.info("Skipping self-play blunder %s: eval drop=%d cp", move.uci(), drop)
            return False
        return True
    except Exception:
        LOG.exception("Self-play quality check failed; move will not reinforce memory")
        return False


# UPDATED: Prefer a continuous legal Polyglot line; only use random legal
# opening moves when the configured book is missing or unreadable.
def _seed_opening(board, book_path):
    opening_plies = random.randint(2, 6)
    if not os.path.isfile(book_path):
        LOG.info("No opening book at %s; using random legal opening moves.", book_path)
        for _ in range(opening_plies):
            if board.is_game_over(claim_draw=True):
                break
            board.push(random.choice(list(board.legal_moves)))
        return

    try:
        with chess.polyglot.open_reader(book_path) as reader:
            for _ in range(opening_plies):
                if board.is_game_over(claim_draw=True):
                    break
                legal = list(board.legal_moves)
                candidates = [
                    entry for entry in reader.find_all(board)
                    if entry.move in legal
                ]
                if not candidates:
                    LOG.info(
                        "Polyglot book has no continuation after %d opening ply/plies; "
                        "starting engine play from this book position.",
                        len(board.move_stack),
                    )
                    break
                board.push(random.choice(candidates).move)
    except (OSError, ValueError, IndexError, chess.polyglot.PolyglotError):
        LOG.warning(
            "Opening book %s is unreadable; using random legal opening moves.",
            book_path,
            exc_info=True,
        )
        board.reset()
        for _ in range(opening_plies):
            if board.is_game_over(claim_draw=True):
                break
            board.push(random.choice(list(board.legal_moves)))


def _play_one(engine_path, active, lock):
    """Play one bounded game. Return False if a real game takes priority."""
    engine = None
    try:
        engine = chess.engine.SimpleEngine.popen_uci(engine_path, timeout=10)
        supported = {name.lower(): name for name in engine.options}
        options = {}
        if "ownbook" in supported:
            options[supported["ownbook"]] = False
        if "hash" in supported:
            options[supported["hash"]] = 32
        if options:
            engine.configure(options)

        board = chess.Board()
        white_positions, black_positions = [], []

        # UPDATED: Seed self-play from 2-6 book plies whenever a valid book line exists.
        _seed_opening(board, BOOK_PATH)

        while not board.is_game_over(claim_draw=True) and len(board.move_stack) < MAX_PLIES:
            if _busy(active, lock):
                LOG.info("Self-play yielded to a live Lichess game.")
                return False

            side = board.turn
            depth = WHITE_DEPTH if side == chess.WHITE else BLACK_DEPTH
            result = engine.play(board, chess.engine.Limit(depth=depth))
            move = result.move
            if move is None or move not in board.legal_moves:
                LOG.warning("Self-play stopped: engine returned no legal move.")
                return False

            fen = board.fen()
            # UPDATED: Only engine-checked self-play moves reinforce W/D/L data.
            if _move_is_quality(engine, board, move):
                (white_positions if side == chess.WHITE else black_positions).append(
                    (fen, move.uci())
                )
            board.push(move)

        if not board.is_game_over(claim_draw=True):
            LOG.info("Self-play game reached %d plies without a result; discarded.", len(board.move_stack))
            return True

        outcome = board.result(claim_draw=True)
        white_result = {"1-0": "win", "0-1": "loss", "1/2-1/2": "draw"}[outcome]
        black_result = {"win": "loss", "loss": "win", "draw": "draw"}[white_result]
        if white_positions:
            record_selfplay_game(white_positions, white_result)
        if black_positions:
            record_selfplay_game(black_positions, black_result)
        LOG.info(
            "Self-play completed: result=%s plies=%d white_moves=%d black_moves=%d",
            outcome, len(board.move_stack), len(white_positions), len(black_positions)
        )
        return True
    except Exception:
        LOG.exception("Idle self-play game failed.")
        return False
    finally:
        if engine is not None:
            try:
                engine.quit()
            except Exception:
                pass


def selfplay_scheduler(engine_path, active, lock):
    """Run a low-priority self-play game only during idle windows."""
    if not ENABLED:
        LOG.info("Idle self-play is disabled by SHADOWBOT_SELFPLAY.")
        return
    LOG.info(
        "Idle self-play enabled: white depth=%d, black depth=%d, max plies=%d",
        WHITE_DEPTH, BLACK_DEPTH, MAX_PLIES
    )
    while True:
        time.sleep(IDLE_SECONDS)
        if _busy(active, lock):
            continue
        LOG.info("No live games; starting one low-priority self-play game.")
        completed = _play_one(engine_path, active, lock)
        if completed:
            time.sleep(GAME_PAUSE)
