#!/usr/bin/env python3
"""Marlin Lichess bot: early, original material-search prototype.

This is a deliberately simple legal-move engine while the C++ search core is
being built. It is not a Stockfish wrapper and makes no strength claims.
"""
import json
import logging
import os
import random
import threading
import time
from typing import Optional

import chess
import requests

API = "https://lichess.org"
TOKEN = os.environ.get("LICHESS_TOKEN")
if not TOKEN:
    raise SystemExit("LICHESS_TOKEN is missing. Set it as an environment variable.")

SESSION = requests.Session()
SESSION.headers.update({
    "Authorization": f"Bearer {TOKEN}",
    "User-Agent": "Marlin-2.0 chess bot (original project)",
})
LOG = logging.getLogger("marlin")
PIECE_VALUE = {
    chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 335,
    chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0,
}
ACTIVE_GAMES = set()
ACTIVE_LOCK = threading.Lock()


def api_post(path: str):
    response = SESSION.post(f"{API}{path}", timeout=20)
    response.raise_for_status()
    return response


def evaluate(board: chess.Board, perspective: bool) -> int:
    """Small original material + centralisation + pawn-advance evaluation."""
    if board.is_checkmate():
        return -100_000 if board.turn == perspective else 100_000
    if board.is_stalemate() or board.is_insufficient_material() or board.can_claim_draw():
        return 0

    score = 0
    for square, piece in board.piece_map().items():
        sign = 1 if piece.color == perspective else -1
        score += sign * PIECE_VALUE[piece.piece_type]
        file_, rank = chess.square_file(square), chess.square_rank(square)
        relative_rank = rank if piece.color == chess.WHITE else 7 - rank
        # Small centre bonus for knights/bishops and advancement bonus for pawns.
        if piece.piece_type in (chess.KNIGHT, chess.BISHOP):
            score += sign * (6 - abs(3.5 - file_) - abs(3.5 - rank)) * 5
        elif piece.piece_type == chess.PAWN:
            score += sign * relative_rank * 7
    return int(score)


def choose_move(board: chess.Board) -> Optional[chess.Move]:
    """Two-ply minimax with alpha-beta pruning; intentionally modest for now."""
    legal = list(board.legal_moves)
    if not legal:
        return None
    random.shuffle(legal)
    root_color = board.turn
    best_move, best_score = legal[0], -10**9
    alpha, beta = -10**9, 10**9

    for move in legal:
        board.push(move)
        if board.is_game_over(claim_draw=True):
            score = evaluate(board, root_color)
        else:
            replies = list(board.legal_moves)
            if not replies:
                score = evaluate(board, root_color)
            else:
                score = 10**9
                for reply in replies:
                    board.push(reply)
                    score = min(score, evaluate(board, root_color))
                    board.pop()
                    if score <= alpha:
                        break
        board.pop()
        if score > best_score:
            best_score, best_move = score, move
        alpha = max(alpha, best_score)
    return best_move


def parse_board(initial_fen: str, moves_text: str) -> chess.Board:
    board = chess.Board() if initial_fen in ("", "startpos") else chess.Board(initial_fen)
    for uci in moves_text.split():
        board.push_uci(uci)
    return board


def play_game(game_id: str, bot_id: str):
    with ACTIVE_LOCK:
        if game_id in ACTIVE_GAMES:
            return
        ACTIVE_GAMES.add(game_id)
    try:
        LOG.info("Watching game %s", game_id)
        response = SESSION.get(
            f"{API}/api/bot/game/stream/{game_id}", stream=True, timeout=(20, 90)
        )
        response.raise_for_status()
        initial_fen = "startpos"
        bot_color = None
        last_move_count = -1

        for raw in response.iter_lines(decode_unicode=True):
            if not raw:
                continue
            event = json.loads(raw)
            if event.get("type") == "gameFull":
                initial_fen = event.get("initialFen", "startpos")
                white = (event.get("white") or {}).get("id", "").lower()
                bot_color = chess.WHITE if white == bot_id.lower() else chess.BLACK
                state = event.get("state", {})
            elif event.get("type") == "gameState":
                state = event
            else:
                continue

            if state.get("status") not in (None, "started"):
                LOG.info("Game %s ended: %s", game_id, state.get("status"))
                break

            moves_text = state.get("moves", "")
            move_count = len(moves_text.split())
            if bot_color is None or move_count == last_move_count:
                continue
            last_move_count = move_count

            board = parse_board(initial_fen, moves_text)
            if board.turn != bot_color or board.is_game_over(claim_draw=True):
                continue

            move = choose_move(board)
            if move is None:
                continue
            LOG.info("Game %s: playing %s", game_id, move.uci())
            api_post(f"/api/bot/game/{game_id}/move/{move.uci()}")

        response.close()
    except requests.RequestException as exc:
        LOG.exception("Network/API error in game %s: %s", game_id, exc)
    except (ValueError, KeyError, chess.InvalidMoveError, chess.IllegalMoveError) as exc:
        LOG.exception("Could not process game %s: %s", game_id, exc)
    finally:
        with ACTIVE_LOCK:
            ACTIVE_GAMES.discard(game_id)


def main():
    profile = SESSION.get(f"{API}/api/account", timeout=20)
    profile.raise_for_status()
    account = profile.json()
    bot_id = account["id"]
    LOG.info("Marlin connected as %s", account.get("username", bot_id))

    while True:
        try:
            with SESSION.get(f"{API}/api/stream/event", stream=True, timeout=(20, 90)) as stream:
                for raw in stream.iter_lines(decode_unicode=True):
                    if not raw:
                        continue
                    event = json.loads(raw)
                    kind = event.get("type")
                    if kind == "challenge":
                        challenge = event.get("challenge", {})
                        challenge_id = challenge.get("id")
                        variant = (challenge.get("variant") or {}).get("key")
                        rated = challenge.get("rated", True)
                        clock = challenge.get("timeControl") or {}
                        base_seconds = clock.get("limit") or 0
                        if variant == "standard" and not rated and base_seconds >= 60:
                            LOG.info("Accepting casual standard challenge %s", challenge_id)
                            api_post(f"/api/challenge/{challenge_id}/accept")
                        elif challenge_id:
                            LOG.info("Declining unsupported challenge %s", challenge_id)
                            api_post(f"/api/challenge/{challenge_id}/decline")
                    elif kind == "gameStart":
                        game_id = (event.get("game") or {}).get("id")
                        if game_id:
                            threading.Thread(
                                target=play_game, args=(game_id, bot_id), daemon=True
                            ).start()
        except (requests.RequestException, json.JSONDecodeError) as exc:
            LOG.warning("Event stream disconnected: %s; reconnecting shortly", exc)
            time.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    main()
