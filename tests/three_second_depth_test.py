#!/usr/bin/env python3
"""Measure the deepest completed iteration within a fixed 3-second UCI budget."""
import argparse
import re
import subprocess
import time
from pathlib import Path

OPTIONS = [
    "UseTranspositionTable", "UseMoveOrdering", "UseHistoryHeuristics",
    "UseLateMoveReductions", "UseNullMovePruning", "UseIterativeDeepening",
    "UseQuiescenceSEE", "UseQuiescenceDeltaPruning", "UseSearchSEEPruning",
    "UseLateMovePruning", "UseFutilityPruning",
    "UseReverseFutilityPruning", "UseAspirationWindows",
]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", default="build/shadowbot")
    parser.add_argument("--movetime-ms", type=int, default=3000)
    parser.add_argument("--hash-mb", type=int, default=256)
    args = parser.parse_args()
    engine = str(Path(args.engine).resolve())
    if not Path(engine).is_file():
        parser.error(f"engine not found: {engine}")
    commands = ["uci", "setoption name OwnBook value false",
                "setoption name SyzygyPath value <empty>",
                "setoption name Move Overhead value 0",
                f"setoption name Hash value {args.hash_mb}"]
    commands += [f"setoption name {name} value true" for name in OPTIONS]
    commands += ["ucinewgame", "position startpos",
                 f"go movetime {args.movetime_ms}", "quit"]
    started = time.perf_counter()
    result = subprocess.run([engine], input="\\n".join(commands)+"\\n",
                            text=True, capture_output=True,
                            timeout=args.movetime_ms/1000+15, check=True)
    wall_ms = (time.perf_counter()-started)*1000
    depths = [int(x) for x in re.findall(r"^info depth (\\d+)", result.stdout, re.M)]
    nodes = re.findall(r"^info nodes (\\d+) time (\\d+) nps (\\d+)", result.stdout, re.M)
    best = re.findall(r"^bestmove (\\S+)", result.stdout, re.M)
    if not depths or not nodes or not best:
        raise SystemExit("FAILED: engine did not return complete depth/time statistics\\n"+result.stdout)
    n, ms, nps = map(int, nodes[-1])
    print(f"position=startpos budget_ms={args.movetime_ms} wall_ms={wall_ms:.1f}")
    print(f"deepest_completed_depth={max(depths)}")
    print(f"nodes={n} search_ms={ms} nps={nps} bestmove={best[-1]}")
    print("enabled_options="+",".join(OPTIONS))
    if max(depths) < 20:
        print("TARGET_NOT_REACHED: depth 20 was not completed in this run.")
    else:
        print("TARGET_REACHED: depth 20 or deeper completed.")
if __name__ == "__main__":
    main()
