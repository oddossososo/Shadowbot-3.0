#!/usr/bin/env python3
"""Generate Shadowbot-only SNN3 training rows with Shadowbot CP and game outcomes."""
from __future__ import annotations
import argparse
import json
import random
import tempfile
import zipfile
from pathlib import Path

import chess
import chess.engine
import chess.polyglot


SOURCE = "shadowbot4-selfplay"


def validate_engine_move(board: chess.Board, result, engine, game_no: int, role: str) -> chess.Move:
    """Use python-chess as an independent rules oracle for every engine move."""
    move = result.move
    if move is not None and move in board.legal_moves:
        return move
    legal = sorted(candidate.uci() for candidate in board.legal_moves)
    engine_id = getattr(engine, "id", {})
    last_move = board.peek().uci() if board.move_stack else "(none; initial position)"
    raw_move = move.uci() if move is not None else "(no move)"
    info = getattr(result, "info", {})
    raise RuntimeError(
        f"{role} engine returned an illegal/no move in game {game_no}: {raw_move}\\n"
        f"FEN: {board.fen(en_passant='fen')}\\n"
        f"Side to move: {'white' if board.turn == chess.WHITE else 'black'}\\n"
        f"Last move: {last_move}\\n"
        f"Engine: {json.dumps(engine_id, sort_keys=True, default=str)}\\n"
        f"Engine info: {json.dumps(info, sort_keys=True, default=str)}\\n"
        f"Legal UCI moves ({len(legal)}): {' '.join(legal)}"
    )



def apply_random_opening(board: chess.Board, rng: random.Random,
                         min_plies: int = 4, max_plies: int = 10) -> int:
    """Deterministic legal-opening fallback used when a book move is unavailable."""
    if min_plies < 0 or max_plies < min_plies:
        raise ValueError("invalid random opening ply range")
    target = rng.randint(min_plies, max_plies)
    played = 0
    for _ in range(target):
        if board.is_game_over(claim_draw=True):
            break
        board.push(rng.choice(list(board.legal_moves)))
        played += 1
    return played


def cp_white(engine, board, depth):
    info = engine.analyse(board, chess.engine.Limit(depth=depth))
    score = info["score"].pov(chess.WHITE).score(mate_score=12000)
    return int(score if score is not None else 0)


def open_polyglot(zip_path, temp_dir):
    path = Path(zip_path)
    if not path.is_file():
        return None
    with zipfile.ZipFile(path) as archive:
        member = next((n for n in archive.namelist() if n.lower().endswith(".bin")), None)
        if member is None:
            return None
        target = Path(temp_dir) / "openings.bin"
        with archive.open(member) as src, target.open("wb") as dst:
            dst.write(src.read())
        if target.stat().st_size == 0 or target.stat().st_size % 16:
            raise ValueError("Polyglot book has invalid 16-byte entry alignment")
        return target


def apply_book_opening(board, reader, rng, min_plies, max_plies):
    target = rng.randint(min_plies, max_plies)
    for _ in range(target):
        if board.is_game_over(claim_draw=True):
            break
        entries = [entry for entry in reader.find_all(board) if entry.move in board.legal_moves] if reader else []
        if entries:
            board.push(rng.choices(entries, weights=[max(1, e.weight) for e in entries])[0].move)
        else:
            board.push(rng.choice(list(board.legal_moves)))


def play_one(shadow, sparring, game_no, args, reader, rng, stream):
    board = chess.Board()
    shadow_color = chess.WHITE if sparring is None or game_no % 2 == 0 else chess.BLACK
    apply_book_opening(board, reader, rng, args.opening_min_plies, args.opening_max_plies)
    rows = []
    mistakes = []
    token = object()
    for _ in range(args.max_plies):
        if board.is_game_over(claim_draw=True):
            break
        mover_is_shadow = sparring is None or board.turn == shadow_color
        if mover_is_shadow:
            result = shadow.play(board, chess.engine.Limit(depth=args.depth),
                                 game=token, info=chess.engine.INFO_SCORE)
            move = validate_engine_move(board, result, shadow, game_no, "Shadowbot")
            score = result.info.get("score")
            cp = score.pov(chess.WHITE).score(mate_score=12000) if score else cp_white(shadow, board, args.depth)
            rows.append({"fen": board.fen(), "cp": int(cp or 0)})
            board.push(move)
        else:
            # External sparring engine supplies moves only; its evaluation is never a label.
            before = cp_white(shadow, board, args.mining_depth)
            result = sparring.play(board, chess.engine.Limit(depth=args.sparring_depth), game=token)
            move = validate_engine_move(board, result, sparring, game_no, "Sparring")
            board.push(move)
            after = cp_white(shadow, board, args.mining_depth)
            drop = before - after if shadow_color == chess.WHITE else after - before
            if drop >= args.mistake_drop_cp:
                mistakes.append({"fen": board.fen(), "cp": cp_white(shadow, board, args.mining_depth)})
    outcome = board.outcome(claim_draw=True)
    if outcome is None:
        print(f"game {game_no}: unfinished at {len(board.move_stack)} plies; excluded", flush=True)
        return
    result_white = 0 if outcome.winner is None else (1 if outcome.winner == chess.WHITE else -1)
    split = "validation" if game_no % 5 == 0 else "train"
    selected = [(row, False) for row in rows] + [(row, True) for row in mistakes for _ in range(3)]
    for row, mined in selected:
        # 70% Shadowbot search score + 30% actual result, in White POV centipawns.
        blended = max(-12000, min(12000, 0.70 * row["cp"] + 0.30 * result_white * 1000.0))
        payload = {"source": SOURCE, "game_id": f"shadowbot4-selfplay-{game_no:06d}",
                   "fen": row["fen"], "cp": row["cp"], "target_cp": blended,
                   "result": result_white, "split": split,
                   "mined": mined}
        stream.write(json.dumps(payload, separators=(",", ":")) + "\n")
    stream.flush()
    print(f"game {game_no}: result={result_white} shadow_positions={len(rows)} "
          f"mined={len(mistakes)} (3x) split={split}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--engine", required=True, help="Shadowbot 4.0 UCI executable")
    ap.add_argument("--output", default="training/data/shadowbot4-selfplay.jsonl")
    ap.add_argument("--games", type=int, default=32)
    ap.add_argument("--depth", type=int, default=8)
    ap.add_argument("--max-plies", type=int, default=240)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--book-zip", default="DCbook_large.zip")
    ap.add_argument("--opening-min-plies", type=int, default=4)
    ap.add_argument("--opening-max-plies", type=int, default=12)
    ap.add_argument("--sparring-engine", default=None)
    ap.add_argument("--sparring-depth", type=int, default=8)
    ap.add_argument("--mining-depth", type=int, default=12)
    ap.add_argument("--mistake-drop-cp", type=int, default=150)
    args = ap.parse_args()
    if args.games < 2 or args.depth < 1 or args.max_plies < 10:
        ap.error("games >= 2, depth >= 1 and max-plies >= 10 are required")
    if args.opening_min_plies < 0 or args.opening_max_plies < args.opening_min_plies:
        ap.error("invalid opening ply range")
    if args.sparring_depth < 1 or args.mining_depth < args.depth or args.mistake_drop_cp < 1:
        ap.error("invalid sparring/mining depth or drop threshold")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    with tempfile.TemporaryDirectory(prefix="shadowbot4-book-") as temp:
        book_path = open_polyglot(args.book_zip, temp)
        reader = chess.polyglot.open_reader(str(book_path)) if book_path else None
        try:
            with chess.engine.SimpleEngine.popen_uci(args.engine) as shadow:
                sparring_context = chess.engine.SimpleEngine.popen_uci(args.sparring_engine) if args.sparring_engine else None
                try:
                    for engine in (shadow, sparring_context):
                        if engine is None:
                            continue
                        supported = {name.lower(): name for name in engine.options}
                        options = {}
                        if "threads" in supported:
                            options[supported["threads"]] = 1
                        if "hash" in supported:
                            options[supported["hash"]] = 128
                        if options:
                            engine.configure(options)
                    with output.open("w", encoding="utf-8") as stream:
                        for number in range(1, args.games + 1):
                            play_one(shadow, sparring_context, number, args, reader, rng, stream)
                finally:
                    if sparring_context is not None:
                        sparring_context.quit()
        finally:
            if reader is not None:
                reader.close()
    print(f"Wrote pure Shadowbot-labelled self-play dataset: {output}", flush=True)


if __name__ == "__main__":
    main()
