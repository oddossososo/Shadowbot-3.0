#!/usr/bin/env python3
"""Small UCI smoke test that exercises the four-worker Lazy SMP path."""
import argparse
import re
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument("--engine", required=True)
args = parser.parse_args()
commands = "uci\nsetoption name Threads value 4\nisready\nposition startpos\ngo depth 6\nquit\n"
run = subprocess.run([args.engine], input=commands, text=True,
                     capture_output=True, timeout=90, check=True)
output = run.stdout
if "option name Threads type spin default 1 min 1 max 64" not in output:
    raise SystemExit("UCI Threads option missing or has incorrect bounds")
if "bestmove " not in output or not re.search(r"^bestmove [a-h][1-8][a-h][1-8][qrbn]?$", output, re.M):
    raise SystemExit("Threads=4 search did not return a legal UCI bestmove")
if not re.search(r"^info nodes [1-9][0-9]* ", output, re.M):
    raise SystemExit("Aggregated node count missing")
print("Threads=4 Lazy SMP UCI smoke test passed")
