#!/usr/bin/env python3
"""Offline per-ply coach analysis. Never imported by the live Lichess bot."""
from __future__ import annotations
import argparse, json, os, tempfile
from pathlib import Path
import chess, chess.engine, chess.pgn

WEIGHTS = {"stockfish": .50, "triumviratus": .50, "reckless": .30}
def cp(info, pov):
    score = info["score"].pov(pov).score(mate_score=10000)
    return int(score if score is not None else 0)

def analyse(pgn_path, output, engines, depth, max_games=0):
    active = {n:p for n,p in engines.items() if p and Path(p).is_file()}
    if set(active) != set(WEIGHTS):
        raise FileNotFoundError("All three coaches are required: " + ", ".join(n for n in WEIGHTS if n not in active))
    opened = {}
    output.parent.mkdir(parents=True, exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=output.name+".",suffix=".tmp",dir=output.parent)
    total=0; games=0
    try:
        for name,path in active.items():
            opened[name]=chess.engine.SimpleEngine.popen_uci(path,timeout=90)
        with os.fdopen(fd,"w",encoding="utf-8") as stream, pgn_path.open(encoding="utf-8",errors="replace") as pgn:
            while max_games<=0 or games<max_games:
                game=chess.pgn.read_game(pgn)
                if game is None: break
                games+=1; board=game.board()
                game_id=f"{game.headers.get('Site','')}|{game.headers.get('Date','')}|{game.headers.get('Round','')}|{games}"
                for ply,move in enumerate(game.mainline_moves()):
                    if board.is_game_over() or move not in board.legal_moves: break
                    mover=board.turn; fen=board.fen(); played_san=board.san(move)
                    before=[]; after=[]; candidates=[]
                    for name,engine in opened.items():
                        root=engine.analyse(board,chess.engine.Limit(depth=depth))
                        pv=root.get("pv",[])
                        best=pv[0] if pv and pv[0] in board.legal_moves else move
                        before.append((WEIGHTS[name],cp(root,mover)))
                        candidates.append((WEIGHTS[name],best))
                        child=board.copy(); child.push(move)
                        info=engine.analyse(child,chess.engine.Limit(depth=depth))
                        after.append((WEIGHTS[name],cp(info,mover)))
                    norm=sum(x[0] for x in before)
                    best_score=round(sum(w*s for w,s in before)/norm)
                    played_score=round(sum(w*s for w,s in after)/norm)
                    cost=max(0,best_score-played_score)
                    # Pick the best move recommended by the highest-weight coach.
                    best_move=max(candidates,key=lambda x:x[0])[1]
                    best_san=board.san(best_move)
                    if cost>=200: label="Major tactical/positional mistake"
                    elif cost>=100: label="Tactical or strategic mistake"
                    elif cost>=50: label="Inaccuracy"
                    else: label="Reasonable move"
                    record={"game_id":game_id,"ply":ply,"fen":fen,"move_uci":move.uci(),
                      "move":played_san,"best_move_uci":best_move.uci(),"better_move":best_san,
                      "evaluation_before_cp":best_score,"evaluation_after_cp":played_score,
                      "cost_cp":cost,"cost_pawns":round(cost/100,2),"mistake":label,
                      "mover":"white" if mover else "black","after_fen":(lambda b:(b.push(move),b.fen())[1])(board.copy()),
                      "split":"validation" if games%5==0 else "train",
                      "teacher_weights":{"stockfish":.50/1.30,"triumviratus":.50/1.30,"reckless":.30/1.30}}
                    stream.write(json.dumps(record,separators=(",",":"))+"\n"); total+=1
                    board.push(move)
                    if total%100==0: stream.flush(); print(f"move analysis: {total} plies",flush=True)
            stream.flush(); os.fsync(stream.fileno())
        os.replace(tmp,output)
    finally:
        for engine in opened.values():
            try: engine.quit()
            except Exception: pass
        try: os.unlink(tmp)
        except FileNotFoundError: pass
    print(f"Analysed {total} moves across {games} games; wrote {output}",flush=True)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pgn",type=Path,required=True); ap.add_argument("--output",type=Path,required=True)
    ap.add_argument("--stockfish",default=os.getenv("STOCKFISH_ENGINE_PATH",""))
    ap.add_argument("--triumviratus",default=os.getenv("TRIUMVIRATUS_ENGINE_PATH",""))
    ap.add_argument("--reckless",default=os.getenv("RECKLESS_ENGINE_PATH",""))
    ap.add_argument("--depth",type=int,default=12); ap.add_argument("--max-games",type=int,default=0)
    a=ap.parse_args()
    if a.depth<1: ap.error("--depth must be positive")
    analyse(a.pgn,a.output,{"stockfish":a.stockfish,"triumviratus":a.triumviratus,"reckless":a.reckless},a.depth,a.max_games)
if __name__=="__main__": main()
