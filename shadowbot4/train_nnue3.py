#!/usr/bin/env python3
"""Offline trainer for the isolated SBNNUE3 32-bucket clipped-pair network."""
from __future__ import annotations
import argparse, json, math
from pathlib import Path
import numpy as np
import chess

INPUTS, BUCKETS, FEATURES, ACC, OUT, HEADS = 768, 32, 24576, 1536, 1536, 8
QA, QB, SCALE = 255, 64, 400
PIECE_SLOTS = 64


def king_bucket(board: chess.Board, color: chess.Color) -> int:
    square = board.king(color)
    if square is None:
        return 0
    rank, file = chess.square_rank(square), chess.square_file(square)
    if color == chess.BLACK:
        rank = 7 - rank
    return rank * 4 + min(file, 7 - file)


def feature_indices(board: chess.Board) -> np.ndarray:
    """Return [white, black, 64] C++-compatible feature IDs; absent=-1."""
    result = np.full((2, PIECE_SLOTS), -1, dtype=np.int32)
    for view, color in enumerate((chess.WHITE, chess.BLACK)):
        bucket = king_bucket(board, color)
        king = board.king(color)
        mirror = king is not None and chess.square_file(king) >= 4
        for slot, (square, piece) in enumerate(board.piece_map().items()):
            rank, file = chess.square_rank(square), chess.square_file(square)
            if color == chess.BLACK:
                rank = 7 - rank
            if mirror:
                file = 7 - file
            relative = 0 if piece.color == color else 6
            result[view, slot] = (bucket * INPUTS +
                (relative + piece.piece_type - 1) * 64 + rank * 8 + file)
    return result


def target_cp(row: dict, board: chess.Board) -> float:
    """Convert a result or move-memory WDL target to side-to-move centipawns."""
    result = float(row["result"])
    if not -1.0 <= result <= 1.0:
        raise ValueError("result must be in [-1, 1]")
    return 400.0 * result * (1 if board.turn else -1)


def load_dataset(path: str, move_results_path: str | None = None):
    train, valid = [], []
    seen_games = set()
    def add(row, board):
        source = row.get("source")
        if source not in ("shadowbot4-selfplay", "shadowbot4-move-memory"):
            raise ValueError("Rejected unsupported training source")
        if source == "shadowbot4-selfplay":
            if "consensus_cp" in row or "teacher" in row or "teacher_cp" in row:
                raise ValueError("Rejected teacher-labelled self-play row")
            game_id = row.get("game_id")
            if not isinstance(game_id, str) or not game_id:
                raise ValueError("Every self-play row must contain a game_id")
            if float(row["result"]) not in (-1.0, 0.0, 1.0):
                raise ValueError("Self-play result must be -1, 0, or 1")
            seen_games.add(game_id)
        result = float(row["result"])
        if not -1.0 <= result <= 1.0:
            raise ValueError("result must be in [-1, 1]")
        weight = float(row.get("weight", 1.0))
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError("training weight must be finite and positive")
        item = (feature_indices(board), target_cp(row, board), weight, board.turn,
                min(HEADS-1, max(0, (len(board.piece_map())-2)//4)))
        (valid if row.get("split") == "validation" else train).append(item)
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        if not raw.strip(): continue
        row = json.loads(raw)
        board = chess.Board(row["fen"])
        if not board.is_valid(): raise ValueError("Invalid FEN in self-play dataset: "+row["fen"])
        add(row, board)
    memory_count = 0
    if move_results_path:
        import hashlib
        memory = json.loads(Path(move_results_path).read_text(encoding="utf-8"))
        if not isinstance(memory, dict):
            raise ValueError("move-results memory must be a JSON object keyed by FEN")
        for fen, moves in memory.items():
            if not isinstance(moves, dict):
                continue
            try:
                fields = str(fen).split()
                if len(fields) == 4:
                    fen_for_board = str(fen) + " 0 1"
                elif len(fields) == 5:
                    fen_for_board = str(fen) + " 1"
                elif len(fields) == 6:
                    fen_for_board = str(fen)
                else:
                    continue
                before = chess.Board(fen_for_board)
                if not before.is_valid():
                    continue
            except Exception:
                continue
            for uci, counts in moves.items():
                if not isinstance(counts, dict):
                    continue
                try:
                    move = chess.Move.from_uci(uci)
                    if not before.is_legal(move):
                        continue
                    wins = max(0, int(counts.get("w", 0)))
                    draws = max(0, int(counts.get("d", 0)))
                    losses = max(0, int(counts.get("l", 0)))
                    total = wins + draws + losses
                    if total < 3:
                        continue
                    mover_score = (wins + 0.5 * draws) / total
                    white_score = mover_score if before.turn == chess.WHITE else 1.0 - mover_score
                    after = before.copy()
                    after.push(move)
                    digest = hashlib.sha256((str(fen) + "|" + uci).encode("utf-8")).digest()
                    split = "validation" if int.from_bytes(digest[:8], "big") % 100 < 20 else "train"
                    row = {
                        "source": "shadowbot4-move-memory",
                        "result": 2.0 * white_score - 1.0,
                        "weight": min(4.0, max(1.0, math.sqrt(total) / 4.0)),
                        "split": split,
                    }
                    add(row, after)
                    memory_count += 1
                except (ValueError, TypeError, OverflowError):
                    continue
        print(f"Loaded {memory_count} published move-memory positions from {move_results_path}", flush=True)
    if len(train) < 32 or len(valid) < 8:
        raise ValueError(f"Need >=32 train and >=8 validation positions after memory import; got {len(train)}/{len(valid)}")
    print(f"Verified source=self-play games={len(seen_games)}", flush=True)
    def pack(rows):
        return (np.stack([x[0] for x in rows]), np.asarray([x[1] for x in rows],np.float32),
                np.asarray([x[2] for x in rows],np.float32),
                np.asarray([x[3] for x in rows],np.bool_),
                np.asarray([x[4] for x in rows],np.int32))
    return pack(train), pack(valid)


def forward(ids, turns, buckets, fb, fw, ow, bias):
    batch = len(ids)
    acc = np.broadcast_to(fb, (batch,2,ACC)).copy()
    for slot in range(PIECE_SLOTS):
        f = ids[:,:,slot]
        mask = f >= 0
        if np.any(mask): acc[mask] += fw[f[mask]]
    clipped = np.clip(acc, 0, QA)
    rows = np.arange(batch)
    stm_view = np.where(turns, 0, 1)
    a = clipped[rows, stm_view]
    b = clipped[rows, 1-stm_view]
    pair = (a*b) / 256.0
    pred = np.einsum("bi,bi->b", pair, ow[buckets]) * (SCALE/(QA*QB)) + bias
    return pred, (acc, clipped, a, b, pair, stm_view)


def train(train_data, valid_data, epochs, batch_size, seed, lr):
    rng = np.random.default_rng(seed)
    ids,y,sw,turns,buckets = train_data
    vi,vy,vs,vturns,vbuckets = valid_data
    fb = np.full(ACC, 12.0, np.float32)
    fw = rng.normal(0,0.025,(FEATURES,ACC)).astype(np.float32)
    ow = rng.normal(0,0.02,(HEADS,OUT)).astype(np.float32)
    bias = np.float32(np.average(y, weights=sw))
    # Sparse Adam state for the large feature table: only active rows are updated.
    m_fw=np.zeros_like(fw); v_fw=np.zeros_like(fw)
    m_fb=np.zeros_like(fb); v_fb=np.zeros_like(fb)
    m_ow=np.zeros_like(ow); v_ow=np.zeros_like(ow)
    m_bias=np.float32(0); v_bias=np.float32(0); step=0
    beta1,beta2,eps=0.9,0.999,1e-8
    best = None; best_loss = float("inf"); stale = 0
    for epoch in range(epochs):
        order = rng.permutation(len(ids)); losses=[]
        for start in range(0,len(order),batch_size):
            ix=order[start:start+batch_size]
            xb,yb,wb,tb,bb=ids[ix],y[ix],sw[ix],turns[ix],buckets[ix]
            wb=wb/max(1e-6,float(wb.mean()))
            pred,cache=forward(xb,tb,bb,fb,fw,ow,bias)
            acc,clipped,a,b,pair,stm_view=cache
            err=pred-yb; d=(2.0/np.sum(wb))*wb*err
            losses.append(float(np.sum(wb*err*err)/np.sum(wb)))
            grad_ow=np.zeros_like(ow)
            for head in np.unique(bb):
                mask=bb==head
                grad_ow[head]=(pair[mask].T@d[mask])*(SCALE/(QA*QB))
            grad_bias=np.sum(d)
            gp=d[:,None]*ow[bb]*(SCALE/(QA*QB))
            ga=gp*b/256.0; gb=gp*a/256.0
            gacc=np.zeros((len(xb),2,ACC),np.float32)
            rows=np.arange(len(xb))
            gacc[rows,stm_view]=ga*((acc[rows,stm_view]>0)&(acc[rows,stm_view]<QA))
            gacc[rows,1-stm_view]=gb*((acc[rows,1-stm_view]>0)&(acc[rows,1-stm_view]<QA))
            gfb=gacc.sum(axis=(0,1))
            active=xb[xb>=0]
            unique,inverse=np.unique(active,return_inverse=True)
            step+=1
            if unique.size:
                row_grad=np.zeros((len(unique),ACC),np.float32)
                flat_grad=np.broadcast_to(gacc[:,:,None,:],(len(xb),2,PIECE_SLOTS,ACC)).reshape(-1,ACC)
                np.add.at(row_grad,inverse,flat_grad[xb.reshape(-1)>=0])
                m_fw[unique]=beta1*m_fw[unique]+(1-beta1)*row_grad
                v_fw[unique]=beta2*v_fw[unique]+(1-beta2)*row_grad*row_grad
                fw[unique]-=lr*(m_fw[unique]/(1-beta1**step))/(np.sqrt(v_fw[unique]/(1-beta2**step))+eps)
            m_fb=beta1*m_fb+(1-beta1)*gfb
            v_fb=beta2*v_fb+(1-beta2)*gfb*gfb
            fb-=lr*(m_fb/(1-beta1**step))/(np.sqrt(v_fb/(1-beta2**step))+eps)
            m_ow=beta1*m_ow+(1-beta1)*grad_ow
            v_ow=beta2*v_ow+(1-beta2)*grad_ow*grad_ow
            ow-=lr*(m_ow/(1-beta1**step))/(np.sqrt(v_ow/(1-beta2**step))+eps)
            m_bias=np.float32(beta1*m_bias+(1-beta1)*grad_bias)
            v_bias=np.float32(beta2*v_bias+(1-beta2)*grad_bias*grad_bias)
            bias-=np.float32(lr*(m_bias/(1-beta1**step))/(math.sqrt(float(v_bias/(1-beta2**step)))+eps))
            np.clip(fb,-32760,32760,out=fb)
            np.clip(fw,-32760,32760,out=fw)
            np.clip(ow,-127,127,out=ow)
        vp,_=forward(vi,vturns,vbuckets,fb,fw,ow,bias)
        val=float(np.average((vp-vy)**2,weights=vs))
        print(f"epoch {epoch+1}/{epochs} train_mse_cp2={np.mean(losses):.1f} validation_mse_cp2={val:.1f}",flush=True)
        if val<best_loss:
            best_loss=val; best=(fb.copy(),fw.copy(),ow.copy(),float(bias)); stale=0
        else: stale+=1
        if stale>=5:
            print("Early stopping: validation did not improve for 5 epochs.",flush=True); break
    if best is None: raise RuntimeError("No valid model checkpoint was produced")
    return best


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dataset",required=True,help="JSONL containing result-labelled self-play positions")
    ap.add_argument("--move-results",default=None,help="Optional published FEN/move WDL memory JSON")
    ap.add_argument("--output",default="training/artifacts/sbnnue3-float.npz")
    ap.add_argument("--epochs",type=int,default=20); ap.add_argument("--batch-size",type=int,default=64)
    ap.add_argument("--seed",type=int,default=7); ap.add_argument("--learning-rate",type=float,default=0.0005)
    
    a=ap.parse_args()
    if a.epochs<1 or a.batch_size<1: ap.error("invalid training options")
    tr,va=load_dataset(a.dataset,a.move_results)
    print(f"Loaded SBNNUE3 rows: train={len(tr[0])}, validation={len(va[0])}",flush=True)
    fb,fw,ow,bias=train(tr,va,a.epochs,a.batch_size,a.seed,a.learning_rate)
    out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    np.savez(out,feature_bias=fb,feature_weights=fw,output_weights=ow,output_bias=np.asarray(bias,np.float32))
    print(f"Saved float checkpoint: {out}",flush=True)

if __name__=="__main__": main()
