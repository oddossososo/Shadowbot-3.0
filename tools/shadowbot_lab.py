#!/usr/bin/env python3
"""Benchmark Stockfish resource profiles and optionally compare engine versions.

Examples:
  python tools/shadowbot_lab.py --engine stockfish --tune
  python tools/shadowbot_lab.py --baseline ./old-engine --candidate ./new-engine --games 40
"""
import argparse
import json
import math
import os
import statistics
import time
from pathlib import Path
import chess
import chess.engine

FENS=[
 chess.STARTING_FEN,
 "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
 "r3k2r/pp1n1ppp/2p1pn2/2bp4/2B1P3/2N1BN2/PPPP1PPP/R2Q1RK1 w kq - 0 9",
 "8/2p5/3p4/1p1P1k2/1P2pP2/4K1P1/8/8 w - - 0 40",
 "6k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 1",
]
OPENINGS=[
 chess.STARTING_FEN,
 "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
 "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2",
 "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
]

def launch(path,threads=1,hash_mb=128):
 e=chess.engine.SimpleEngine.popen_uci(path,timeout=30)
 opts=e.options; cfg={}
 if "Threads" in opts:cfg["Threads"]=threads
 if "Hash" in opts:cfg["Hash"]=hash_mb
 if cfg:e.configure(cfg)
 return e

def benchmark(path,tune):
 cpu=max(1,os.cpu_count() or 1)
 candidates=[(1,128),(min(2,cpu),256),(min(4,cpu),512)] if tune else [(min(2,cpu),256)]
 reports=[]
 for threads,hash_mb in candidates:
  e=launch(path,threads,hash_mb);times=[];depths=[];nodes=[]
  try:
   for fen in FENS:
    start=time.perf_counter()
    info=e.analyse(chess.Board(fen),chess.engine.Limit(time=0.75))
    times.append(time.perf_counter()-start);depths.append(int(info.get("depth",0)));nodes.append(int(info.get("nodes",0)))
  finally:e.quit()
  row={"threads":threads,"hash_mb":hash_mb,"median_seconds":round(statistics.median(times),4),
       "median_depth":statistics.median(depths),"total_nodes":sum(nodes),
       "nodes_per_second":round(sum(nodes)/max(sum(times),0.001))}
  reports.append(row);print(json.dumps(row))
 best=max(reports,key=lambda x:(x["median_depth"],x["nodes_per_second"]))
 Path("shadowbot-tuning.json").write_text(json.dumps(best,indent=2)+"\n")
 print("Selected benchmark profile:",json.dumps(best))
 return best

def play_game(white_path,black_path,opening,seconds,increment):
 w=launch(white_path);b=launch(black_path);board=chess.Board(opening)
 clocks={chess.WHITE:seconds,chess.BLACK:seconds}
 try:
  while not board.is_game_over(claim_draw=True) and board.fullmove_number<=250:
   side=board.turn;e=w if side else b;start=time.monotonic()
   result=e.play(board,chess.engine.Limit(white_clock=clocks[chess.WHITE],black_clock=clocks[chess.BLACK],
                                          white_inc=increment,black_inc=increment))
   clocks[side]-=time.monotonic()-start
   if clocks[side]<=0 or result.move is None:return "0-1" if side else "1-0"
   clocks[side]+=increment;board.push(result.move)
  outcome=board.outcome(claim_draw=True)
  return outcome.result() if outcome else "1/2-1/2"
 finally:w.quit();b.quit()

def paired_match(baseline,candidate,games,seconds,increment):
 scores=[]
 for i in range(games):
  candidate_white=(i%2==0);opening=OPENINGS[i%len(OPENINGS)]
  result=play_game(candidate if candidate_white else baseline,baseline if candidate_white else candidate,
                   opening,seconds,increment)
  white_score=1.0 if result=="1-0" else 0.0 if result=="0-1" else 0.5
  score=white_score if candidate_white else 1.0-white_score;scores.append(score)
  print(json.dumps({"game":i+1,"result":result,"candidate_color":"white" if candidate_white else "black","candidate_score":score}))
 mean=sum(scores)/len(scores)
 elo=400*math.log10(mean/(1-mean)) if 0<mean<1 else (float("inf") if mean==1 else float("-inf"))
 variance=sum((x-mean)**2 for x in scores)/max(1,len(scores)-1)
 se=math.sqrt(variance/len(scores))
 margin=1.96*(400/(math.log(10)*mean*(1-mean)))*se if 0<mean<1 else float("inf")
 report={"games":len(scores),"score":round(mean,4),"estimated_elo_difference":round(elo,1) if math.isfinite(elo) else str(elo),
         "approx_95pct_interval":[round(elo-margin,1),round(elo+margin,1)] if math.isfinite(elo) and math.isfinite(margin) else None,
         "warning":"Small samples have wide uncertainty; this is a relative estimate, not an official rating."}
 Path("shadowbot-match-report.json").write_text(json.dumps(report,indent=2)+"\n")
 print(json.dumps(report,indent=2))

def main():
 p=argparse.ArgumentParser()
 p.add_argument("--engine",default=os.environ.get("STOCKFISH_ENGINE_PATH","stockfish"))
 p.add_argument("--tune",action="store_true")
 p.add_argument("--baseline");p.add_argument("--candidate")
 p.add_argument("--games",type=int,default=40);p.add_argument("--seconds",type=float,default=2.0)
 p.add_argument("--increment",type=float,default=0.1)
 a=p.parse_args()
 if a.baseline and a.candidate:paired_match(a.baseline,a.candidate,max(2,a.games),a.seconds,a.increment)
 else:benchmark(a.engine,a.tune)
if __name__=="__main__":main()
