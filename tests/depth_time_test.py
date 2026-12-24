#!/usr/bin/env python3
"""Measure Shadowbot's elapsed time, nodes and NPS at each fixed search depth."""

# UPDATED: Standalone depth-vs-time benchmark; does not modify engine search/evaluation.
import argparse
import re
import subprocess
import sys
import time
from pathlib import Path


def run_depth(engine: str, depth: int, timeout: float):
    commands = [
        "uci",
        "setoption name OwnBook value false",
        "setoption name SyzygyPath value <empty>",
        "ucinewgame",
        "position startpos",
        f"go depth {depth}",
        "quit",
    ]
    started = time.perf_counter()
    result = subprocess.run(
        [engine],
        input="\n".join(commands) + "\n",
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    wall_ms = (time.perf_counter() - started) * 1000
    output = result.stdout
    if result.returncode != 0:
        raise RuntimeError(result.stderr or output or f"engine exited {result.returncode}")

    reached = [int(x) for x in re.findall(r"^info depth (\d+)", output, re.MULTILINE)]
    totals = re.findall(
        r"^info nodes (\d+) time (\d+)(?: nps (\d+))?",
        output,
        re.MULTILINE,
    )
    best = re.findall(r"^bestmove (\S+)", output, re.MULTILINE)
    if not totals or not best:
        raise RuntimeError(f"depth {depth}: missing final search statistics\n{output}")

    nodes, engine_ms, reported_nps = totals[-1]
    nodes = int(nodes)
    engine_ms = int(engine_ms)
    nps = int(reported_nps) if reported_nps else nodes * 1000 // max(1, engine_ms)
    return max(reached, default=0), nodes, engine_ms, wall_ms, nps, best[-1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", default="build/shadowbot")
    parser.add_argument("--max-depth", type=int, default=20)
    parser.add_argument("--start-depth", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=60,
                        help="maximum seconds allowed for each depth")
    args = parser.parse_args()

    engine = str(Path(args.engine).resolve())
    if not Path(engine).is_file():
        parser.error(f"engine not found: {engine}")
    if not 1 <= args.start_depth <= args.max_depth <= 64:
        parser.error("depths must satisfy 1 <= start-depth <= max-depth <= 64")

    print(f"Shadowbot depth/time test | engine={engine}")
    print("Position: startpos | OwnBook: off | Syzygy: off")
    print("depth | reached | nodes | engine ms | wall ms | nodes/sec | bestmove")
    print("-" * 92)

    for requested in range(args.start_depth, args.max_depth + 1):
        try:
            reached, nodes, engine_ms, wall_ms, nps, best = run_depth(
                engine, requested, args.timeout
            )
        except subprocess.TimeoutExpired:
            print(f"{requested:5d} | TIMEOUT after {args.timeout:.1f}s")
            break
        except Exception as exc:
            print(f"FAILED at requested depth {requested}: {exc}", file=sys.stderr)
            return 1

        print(
            f"{requested:5d} | {reached:7d} | {nodes:9,d} | "
            f"{engine_ms:9,d} | {wall_ms:7.1f} | {nps:10,d} | {best}",
            flush=True,
        )
        if reached < requested:
            print("Search did not complete the requested depth; stopping.")
            break

    print("\nTip: compare runs on the same machine, with the same build and Hash setting.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
