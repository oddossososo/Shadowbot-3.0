#!/usr/bin/env python3
"""Perft, tactical regression, and a reproducible fixed-depth NPS smoke test."""
import argparse
import re
import subprocess
import tempfile
from pathlib import Path
import chess

def run_engine(engine, commands, timeout=120):
    result = subprocess.run([engine], input="\n".join(commands) + "\n",
                            text=True, capture_output=True, timeout=timeout, check=True)
    if result.returncode != 0:
        raise AssertionError(result.stderr or result.stdout)
    return result.stdout

def parse_perft(output):
    matches = re.findall(r"perft depth (\d+) nodes (\d+)", output)
    return {int(depth): int(nodes) for depth, nodes in matches}

def perft_tests(engine):
    start = run_engine(engine, ["uci", "position startpos",
                                "perft 1", "perft 2", "perft 3", "perft 4", "quit"])
    got = parse_perft(start)
    expected = {1: 20, 2: 400, 3: 8902, 4: 197281}
    if got != expected:
        raise AssertionError(f"startpos perft mismatch: expected {expected}, got {got}")
    print(f"PASS startpos perft: {got}")

    kiwipete_fen = "r3k2r/p1ppqpb1/bn2pnp1/2pP4/1p2P3/2N2N2/PPQBBPPP/R3K2R w KQkq - 0 1"
    kiwipete = run_engine(engine, ["uci", f"position fen {kiwipete_fen}",
                                  "perft 1", "perft 2", "perft 3", "quit"])
    got = parse_perft(kiwipete)
    expected = {1: 48, 2: 2039, 3: 97862, 4: 4085603}
    if got != expected:
        raise AssertionError(f"Kiwipete perft mismatch: expected {expected}, got {got}")
    print(f"PASS Kiwipete perft: {got}")

def tactical_tests(engine):
    mate_fen = "7k/8/5KQ1/8/8/8/8/8 w - - 0 1"
    output = run_engine(engine, ["uci", "setoption name OwnBook value false",
                                 "setoption name SyzygyPath value <empty>",
                                 f"position fen {mate_fen}", "go depth 4", "quit"])
    best = re.findall(r"^bestmove (\S+)", output, re.MULTILINE)
    if not best:
        raise AssertionError("mate-in-one test: engine did not return bestmove")
    board = chess.Board(mate_fen)
    move = chess.Move.from_uci(best[-1])
    if move not in board.legal_moves:
        raise AssertionError(f"mate-in-one test: illegal move {move.uci()}")
    board.push(move)
    if not board.is_checkmate():
        raise AssertionError(f"mate-in-one missed: engine chose {move.uci()}")
    print(f"PASS mate-in-one: {move.uci()}")

    # Regression from the earlier game: after 1.e4 e5 2.Nc3 Nf6 3.f4 exf4
    # 4.e5, moving the h8 rook to g8 walks it onto the open g-file.
    board = chess.Board()
    for san in ["e4", "e5", "Nc3", "Nf6", "f4", "exf4", "e5"]:
        board.push_san(san)
    moves = " ".join(move.uci() for move in board.move_stack)
    output = run_engine(engine, ["uci", "setoption name OwnBook value false",
                                 "setoption name SyzygyPath value <empty>",
                                 f"position startpos moves {moves}", "go depth 8", "quit"], timeout=180)
    best = re.findall(r"^bestmove (\S+)", output, re.MULTILINE)
    if not best:
        raise AssertionError("Rg8 regression: engine did not return bestmove")
    if best[-1] == "h8g8":
        raise AssertionError("Rg8 regression: engine repeated the rook move from the blunder game")
    print(f"PASS Rg8 regression: chose {best[-1]}, not h8g8")

def eval_weight_tests(engine):
    with tempfile.TemporaryDirectory() as directory:
        weights = Path(directory) / "eval-weights.json"
        weights.write_text(
            '{"pawn_structure":1200,"king_safety":1100,"mobility":2}',
            encoding="utf-8",
        )
        output = run_engine(engine, [
            "uci", f"setoption name EvalWeightsFile value {weights}",
            "position startpos", "go depth 2", "quit",
        ])
        if "evaluation weights loaded: pawn=1200 king=1100 mobility=2" not in output:
            raise AssertionError(f"evaluation weights were not loaded:\\n{output}")
        print("PASS offline-trained evaluation weights load")


def benchmark(engine):
    output = run_engine(engine, ["uci", "setoption name OwnBook value false",
                                 "setoption name SyzygyPath value <empty>",
                                 "position startpos", "go depth 6", "quit"], timeout=180)
    depths = [int(x) for x in re.findall(r"^info depth (\d+)", output, re.MULTILINE)]
    totals = re.findall(r"^info nodes (\d+) time (\d+)", output, re.MULTILINE)
    if not depths or max(depths) < 6 or not totals:
        raise AssertionError(f"fixed-depth benchmark did not finish depth 6:\n{output}")
    nodes, elapsed_ms = map(int, totals[-1])
    nps = nodes * 1000 // max(1, elapsed_ms)
    print(f"BENCH startpos depth=6 nodes={nodes} time_ms={elapsed_ms} nps={nps}")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", required=True)
    args = parser.parse_args()
    perft_tests(args.engine)
    tactical_tests(args.engine)
    eval_weight_tests(args.engine)
    benchmark(args.engine)

if __name__ == "__main__":
    main()