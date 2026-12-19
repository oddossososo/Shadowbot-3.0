#!/usr/bin/env python3
"""Extended legal-move perft regression suite for special chess rules."""
import argparse
import re
import subprocess

# Standard Chess Programming Wiki perft positions. Together these exercise
# en-passant legality, castling, checks/pins, promotions and underpromotions.
CASES = [
    (
        "position 3: en-passant and rook endgame",
        "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
        {1: 14, 2: 191, 3: 2812, 4: 43238},
    ),
    (
        "position 4: castling, checks and promotions",
        "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
        {1: 6, 2: 264, 3: 9467, 4: 422333},
    ),
    (
        "position 5: promotion and underpromotion",
        "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
        {1: 44, 2: 1486, 3: 62379, 4: 2103487},
    ),
    (
        "position 6: middlegame pins and checks",
        "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
        {1: 46, 2: 2079, 3: 89890, 4: 3894594},
    ),
]


def run_case(engine, name, fen, expected, timeout):
    commands = ["uci", f"position fen {fen}"]
    commands.extend(f"perft {depth}" for depth in expected)
    commands.append("quit")
    result = subprocess.run(
        [engine], input="\n".join(commands) + "\n",
        text=True, capture_output=True, timeout=timeout, check=True,
    )
    found = {
        int(depth): int(nodes)
        for depth, nodes in re.findall(
            r"perft depth (\d+) nodes (\d+)", result.stdout
        )
    }
    if found != expected:
        raise AssertionError(
            f"{name}: expected {expected}, got {found}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    print(f"PASS {name}: {found}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    for name, fen, expected in CASES:
        run_case(args.engine, name, fen, expected, args.timeout)
    print("PASS all extended perft cases")


if __name__ == "__main__":
    main()
