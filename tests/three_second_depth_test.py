#!/usr/bin/env python3
"""A/B benchmark Shadowbot search features under identical 3-second budgets."""
import re
import subprocess
import time
from pathlib import Path

OPTIONS = [
    "UseTranspositionTable", "UseMoveOrdering", "UseHistoryHeuristics",
    "UseLateMoveReductions", "UseNullMovePruning", "UseIterativeDeepening",
    "UseQuiescenceSEE", "UseQuiescenceDeltaPruning", "UseSearchSEEPruning",
    "UseLateMovePruning", "UseFutilityPruning",
    "UseReverseFutilityPruning", "UseProbCut", "UseRazoring",
    "UseCaptureFutilityPruning", "UseHistoryPruning",
    "UseExtendedFutilityPruning", "UseMultiCutPruning", "UseAspirationWindows",
]
FEATURES = [
    "UseRazoring", "UseCaptureFutilityPruning", "UseHistoryPruning",
    "UseExtendedFutilityPruning", "UseMultiCutPruning",
]
BASELINE_NPS = 1_900_000  # Step 1A reference, nodes per second
POSITIONS = {
    "startpos": "position startpos",
    "middlegame": "position fen r3k2r/ppp2ppp/2n1bn2/2bpp3/8/2P1PN2/PP1NBPPP/R1BQ1RK1 w kq - 0 1",
}

def run(engine, position, enabled, label):
    # Iterative deepening is a benchmark invariant: without it, a 3-second
    # search may time out before completing its first iteration and emit no
    # "info depth" line. Keep it enabled while isolating the tested feature.
    enabled = set(enabled) | {"UseIterativeDeepening"}
    commands = ["uci", "setoption name OwnBook value false",
                "setoption name SyzygyPath value <empty>",
                "setoption name Move Overhead value 0",
                "setoption name Hash value 256"]
    commands += [f"setoption name {name} value {'true' if name in enabled else 'false'}"
                 for name in OPTIONS]
    commands += ["ucinewgame", position, "go movetime 3000", "quit"]
    started = time.perf_counter()
    result = subprocess.run([engine], input="\n".join(commands)+"\n",
                            text=True, capture_output=True,
                            timeout=18, check=True)
    wall_ms = (time.perf_counter()-started)*1000
    depths = [int(x) for x in re.findall(r"^info depth (\d+)", result.stdout, re.M)]
    stats = re.findall(r"^info nodes (\d+) time (\d+) nps (\d+)", result.stdout, re.M)
    best = re.findall(r"^bestmove (\S+)", result.stdout, re.M)
    if not depths or not stats or not best:
        raise RuntimeError(f"{label} produced incomplete UCI output:\n{result.stdout}\n{result.stderr}")
    nodes, ms, nps = map(int, stats[-1])
    activity = re.findall(r"^info string selective (.+)$", result.stdout, re.M)
    return {"label": label, "depth": max(depths), "nodes": nodes,
            "search_ms": ms, "wall_ms": wall_ms, "nps": nps, "bestmove": best[-1],
            "activity": activity[-1] if activity else "missing"}

def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", default="build/shadowbot")
    args = parser.parse_args()
    engine = str(Path(args.engine).resolve())
    if not Path(engine).is_file():
        parser.error(f"engine not found: {engine}")

    for position_name, position in POSITIONS.items():
        baseline_enabled = set(OPTIONS) - set(FEATURES)
        baseline = run(engine, position, baseline_enabled, f"{position_name}/existing-only")
        print(f"{baseline['label']}: depth={baseline['depth']} nodes={baseline['nodes']} "
              f"nps={baseline['nps']} vs_1.9M={baseline['nps'] / BASELINE_NPS * 100:.1f}% bestmove={baseline['bestmove']}")

        # Isolate each feature while retaining iterative deepening for a
        # comparable fixed-time search and a completed depth result.
        for feature in FEATURES:
            result = run(engine, position, {feature}, f"{position_name}/{feature}")
            depth_delta = result["depth"] - baseline["depth"]
            nps_delta = (result["nps"] / baseline["nps"] - 1) * 100 if baseline["nps"] else 0
            print(f"{result['label']}: depth={result['depth']} nodes={result['nodes']} "
                  f"nps={result['nps']} depth_delta={depth_delta:+d} "
                  f"nps_delta={nps_delta:+.1f}% bestmove={result['bestmove']} "
                  f"activity=[{result['activity']}]")

        full = run(engine, position, set(OPTIONS), f"{position_name}/all-on")
        delta = full["depth"] - baseline["depth"]
        pct = (full["nps"] / baseline["nps"] - 1) * 100 if baseline["nps"] else 0
        print(f"{full['label']}: depth={full['depth']} nodes={full['nodes']} "
              f"nps={full['nps']} vs_1.9M={full['nps'] / BASELINE_NPS * 100:.1f}% depth_delta={delta:+d} "
              f"nps_delta={pct:+.1f}% bestmove={full['bestmove']} "
              f"activity=[{full['activity']}]")
        if delta < 0 and pct < -5:
            print(f"REGRESSION: combined features slower on {position_name}")
        elif delta > 0 or pct > 5:
            print(f"IMPROVEMENT: combined features faster on {position_name}")
        else:
            print(f"NO_CLEAR_SPEED_WIN: combined features similar on {position_name}")
        baseline_pct = (full["nps"] / BASELINE_NPS - 1) * 100
        print(f"BASELINE_COMPARISON {position_name}: reference={BASELINE_NPS} nps={full['nps']} delta={baseline_pct:+.1f}%")

if __name__ == "__main__":
    main()
