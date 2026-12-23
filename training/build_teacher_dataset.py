#!/usr/bin/env python3
"""Build a deduplicated, game-split, three-teacher dataset for Shadowbot.

Each output line is one position (JSONL). Scores are always White POV.
This tool is offline and never runs from the live Lichess move loop.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

import chess
import chess.engine
import chess.pgn

DEFAULT_WEIGHTS = {"stockfish": 0.50, "triumviratus": 0.50, "reckless": 0.30}


def parse_weights(raw: str) -> dict[str, float]:
    values = {}
    for item in raw.split(","):
        name, sep, value = item.partition("=")
        if not sep:
            raise ValueError(f"Invalid teacher weight: {item!r}; use name=value")
        values[name.strip().lower()] = float(value)
    if not {"stockfish", "reckless"}.issubset(values) or set(values) - set(DEFAULT_WEIGHTS):
        raise ValueError("Weights must include stockfish and reckless; triumviratus is the third coach")
    if any(v < 0 for v in values.values()) or sum(values.values()) <= 0:
        raise ValueError("Teacher weights must be non-negative and have a positive sum")
    total = sum(values.values())
    return {k: v / total for k, v in values.items()}


def stable_game_split(game_key: str, validation_percent: int) -> str:
    digest = hashlib.sha256(game_key.encode("utf-8")).digest()
    bucket = int.from_bytes(digest[:8], "big") % 100
    return "validation" if bucket < validation_percent else "train"


def atomic_write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def position_strata(board: chess.Board) -> list[str]:
    pieces = len(board.piece_map())
    tags = []
    if 8 <= pieces <= 20:
        tags.append("complex_endgame")
    white = board.pieces(chess.PAWN, chess.WHITE)
    black = board.pieces(chess.PAWN, chess.BLACK)
    locked = 0
    for sq in white:
        if sq + 8 in black:
            locked += 1
    for sq in black:
        if sq - 8 in white:
            locked += 1
    if pieces >= 20 and len(white) + len(black) >= 8 and locked >= 3:
        tags.append("closed_pawn_middlegame")
    king = board.king(not board.turn)
    if king is not None:
        zone = chess.BB_KING_ATTACKS[king] | chess.BB_SQUARES[king]
        pressure = sum(len(board.attackers(board.turn, sq)) for sq in chess.scan_forward(zone))
        if pressure >= 5:
            tags.append("dynamic_king_attack")
    return tags


def build_dataset(pgn_path: Path, output: Path, engines: dict[str, str],
                  depth: int, max_positions: int, weights: dict[str, float],
                  validation_percent: int) -> dict:
    required = {"stockfish", "reckless"}
    missing = [name + "=" + str(engines.get(name, "")) for name in required
               if not engines.get(name) or not Path(engines[name]).is_file()]
    if missing:
        raise FileNotFoundError("Required teacher executable(s) missing: " + ", ".join(missing))
    # This three-coach configuration deliberately excludes Lc0.
    # Triumviratus is a first-class coach here, not an Lc0 fallback.
    engines.pop("lc0", None)
    weights.pop("lc0", None)
    if not engines.get("lc0") or not Path(engines["lc0"]).is_file():
        engines.pop("lc0", None)
        weights.pop("lc0", None)
        engines.pop("triumviratus", None) if not engines.get("triumviratus") else None
    active_weights = {k: weights[k] for k in engines if weights.get(k, 0) > 0}
    total = sum(active_weights.values())
    active_weights = {k: v / total for k, v in active_weights.items()}
    opened = {}
    triumviratus_path = engines.get("triumviratus", "")

    def activate_triumviratus() -> bool:
        """Start Triumviratus only as the fallback when Lc0 is unavailable."""
        if "triumviratus" in opened:
            return True
        if not triumviratus_path or not Path(triumviratus_path).is_file():
            print("WARNING: Triumviratus fallback binary is unavailable.")
            return False
        try:
            opened["triumviratus"] = chess.engine.SimpleEngine.popen_uci(
                triumviratus_path, timeout=90
            )
            print("Using Triumviratus 9.0 as the Lc0 fallback teacher.")
            return True
        except Exception as exc:
            print("WARNING: Triumviratus fallback failed to start: " + str(exc))
            return False

    rows_by_fen = {}
    strata_counts = {"complex_endgame": 0, "closed_pawn_middlegame": 0, "dynamic_king_attack": 0, "tactical": 0}
    skipped_tactical = skipped_strata = skipped_blowout = 0
    games_seen = 0
    try:
        for name, path in list(engines.items()):
            if name == "triumviratus" and "lc0" in opened:
                continue
            try:
                if name == "lc0":
                    lc0_weights = os.environ.get("LC0_WEIGHTS_PATH", "")
                    if not lc0_weights or not Path(lc0_weights).is_file():
                        raise FileNotFoundError("No compatible Lc0 weights file supplied")
                opened[name] = chess.engine.SimpleEngine.popen_uci(path, timeout=90)
                if name == "lc0":
                    opened[name].configure({"WeightsFile": lc0_weights})
            except Exception as exc:
                if name not in {"lc0", "triumviratus"}:
                    raise
                print("WARNING: " + name + " unavailable (" + str(exc) + "); continuing with available teachers.")
                engine = opened.pop(name, None)
                if engine:
                    try: engine.quit()
                    except Exception: pass
                engines.pop(name, None)
                active_weights.pop(name, None)
        total = sum(active_weights.values())
        active_weights = {k: v / total for k, v in active_weights.items()}
        if "lc0" in opened:
            active_weights.pop("triumviratus", None)
        else:
            if activate_triumviratus():
                active_weights["triumviratus"] = weights.get("triumviratus", 0.30)
            active_weights.pop("lc0", None)
        total = sum(active_weights.values())
        active_weights = {k: v / total for k, v in active_weights.items()} if total else {}
        if not {"stockfish", "reckless"}.issubset(opened):
            raise RuntimeError("Stockfish and Reckless must both start successfully")
        with pgn_path.open("r", encoding="utf-8", errors="replace") as pgn:
            while len(rows_by_fen) < max_positions:
                game = chess.pgn.read_game(pgn)
                if game is None:
                    break
                games_seen += 1
                headers = game.headers
                game_key = "|".join((headers.get("Site", ""), headers.get("Date", ""),
                                     headers.get("Round", ""), headers.get("White", ""),
                                     headers.get("Black", ""), str(games_seen)))
                result = headers.get("Result")
                result_value = {"1-0": 1, "0-1": -1, "1/2-1/2": 0}.get(result)
                split = stable_game_split(game_key, validation_percent)
                board = game.board()
                for ply, move in enumerate(game.mainline_moves()):
                    if len(rows_by_fen) >= max_positions:
                        break
                    if not board.is_valid() or board.is_game_over():
                        board.push(move)
                        continue
                    tags = position_strata(board)
                    # Keep forcing positions instead of filtering tactics out of
                    # the NNUE corpus; teacher scores supervise these positions too.
                    if board.is_check() or board.is_capture(move) or board.gives_check(move):
                        tags.append("tactical")
                    # Review every position in each imported past game.
                    # Stratified tags still boost important tactical/endgame cases,
                    # while ordinary positions remain in the general training mix.
                    if not tags:
                        tags.append("general")
                    fen = board.fen()
                    if fen not in rows_by_fen:
                        teacher_scores = {}
                        failed_optional = False
                        for name, engine in list(opened.items()):
                            try:
                                info = engine.analyse(board, chess.engine.Limit(depth=depth))
                                score = info["score"].pov(chess.WHITE).score(mate_score=10000)
                                if score is None:
                                    raise ValueError("teacher returned no centipawn score")
                                teacher_scores[name] = {"cp": int(score), "depth": depth}
                            except Exception as exc:
                                if name not in {"lc0", "triumviratus"}:
                                    raise
                                print("WARNING: " + name + " analysis failed (" + str(exc) + ").")
                                try: engine.quit()
                                except Exception: pass
                                opened.pop(name, None)
                                active_weights.pop(name, None)
                                if name == "lc0" and activate_triumviratus():
                                    active_weights["triumviratus"] = weights.get("triumviratus", 0.30)
                                failed_optional = True
                                break
                        if failed_optional:
                            teacher_scores = {}
                            total = sum(active_weights.values())
                            active_weights = {k: v / total for k, v in active_weights.items()}
                        if len(teacher_scores) == len(opened) and teacher_scores:
                            consensus = round(sum(active_weights[n] * teacher_scores[n]["cp"] for n in teacher_scores))
                            if abs(consensus) > 900:
                                skipped_blowout += 1
                            else:
                                rows_by_fen[fen] = {
                                    "format": 3, "fen": fen, "teachers": teacher_scores,
                                    "teacher_weights": {n: active_weights[n] for n in teacher_scores}, "consensus_cp": consensus,
                                    "result": result_value, "source": "pgn",
                                    "game_id": hashlib.sha256(game_key.encode()).hexdigest()[:16],
                                    "ply": ply, "split": split, "strata": tags,
                                }
                                for tag in tags:
                                    strata_counts[tag] += 1
                    board.push(move)
    finally:
        for engine in opened.values():
            try:
                engine.quit()
            except Exception:
                pass
    rows = list(rows_by_fen.values())
    if len(rows) < 100:
        raise ValueError(f"Only {len(rows)} stratified positions collected; at least 100 are required.")
    train_count = sum(row["split"] == "train" for row in rows)
    validation_count = len(rows) - train_count
    if not train_count or not validation_count:
        raise ValueError("Dataset needs both training and validation games; add more PGNs.")
    atomic_write_jsonl(output, rows)
    summary = {
        "format": 3, "dataset": str(output), "positions": len(rows),
        "games_seen": games_seen, "train_positions": train_count,
        "validation_positions": validation_count, "teachers": list(opened),
        "weights": active_weights, "depth": depth, "deduplicated_by": "full_fen",
        "strata": strata_counts, "skipped_tactical": skipped_tactical,
        "skipped_unstratified": skipped_strata, "skipped_blowouts": skipped_blowout,
    }
    output.with_suffix(output.suffix + ".summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pgn", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("training/teacher-dataset-v2.jsonl"))
    parser.add_argument("--stockfish", default=os.getenv("STOCKFISH_ENGINE_PATH", ""))
    parser.add_argument("--lc0", default=os.getenv("LC0_ENGINE_PATH", ""))
    parser.add_argument("--reckless", default=os.getenv("RECKLESS_ENGINE_PATH", ""))
    parser.add_argument("--depth", type=int, default=16)
    parser.add_argument("--max-positions", type=int, default=10000)
    parser.add_argument("--validation-percent", type=int, default=20)
    parser.add_argument("--weights", default="stockfish=0.50,triumviratus=0.50,reckless=0.30")
    args = parser.parse_args()
    if not 10 <= args.validation_percent <= 40:
        parser.error("--validation-percent must be between 10 and 40")
    if args.depth < 1 or args.max_positions < 100:
        parser.error("--depth must be positive and --max-positions at least 100")
    engines = {"stockfish": args.stockfish, "lc0": args.lc0, "reckless": args.reckless, "triumviratus": os.getenv("TRIUMVIRATUS_ENGINE_PATH", "")}
    summary = build_dataset(args.pgn, args.output, engines, args.depth,
                            args.max_positions, parse_weights(args.weights),
                            args.validation_percent)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
