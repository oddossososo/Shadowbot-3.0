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


def target_cp(row: dict, board: chess.Board, wdl_lambda: float) -> float:
    cp = float(row["consensus_cp"]) * (1 if board.turn else -1)
    p_teacher = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, cp / 400.0))))
    result = row.get("result")
    p_wdl = 0.5 if result is None else ((float(result) * (1 if board.turn else -1)) + 1) / 2
    p = min(0.9975, max(0.0025, wdl_lambda * p_wdl + (1-wdl_lambda) * p_teacher))
    return 400.0 * math.log(p / (1.0-p))


def load_dataset(path: str, move_costs: str | None, wdl_lambda: float):
    train, valid = [], []
    def add(row, board, target, weight=1.0):
        item = (feature_indices(board), float(target), float(weight), board.turn,
                min(HEADS-1, max(0, (len(board.piece_map())-2)//4)))
        (valid if row.get("split") == "validation" else train).append(item)
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        if not raw.strip(): continue
        row = json.loads(raw); board = chess.Board(row["fen"])
        if not board.is_valid(): raise ValueError("Invalid FEN in teacher dataset: "+row["fen"])
        tags = set(row.get("strata", [])); weight = 1.0
        for tag, factor in (("closed_pawn_middlegame",1.35),("dynamic_king_attack",1.35),
                            ("complex_endgame",1.20),("tactical",1.25)):
            if tag in tags: weight *= factor
        add(row, board, target_cp(row, board, wdl_lambda), weight)
    if move_costs:
        for raw in Path(move_costs).read_text(encoding="utf-8").splitlines():
            if not raw.strip(): continue
            row = json.loads(raw); board = chess.Board(row["after_fen"])
            add(row, board, -float(row["evaluation_after_cp"]),
                1.5 if float(row.get("cost_cp", 0)) >= 100 else 1.2)
    if len(train) < 32 or len(valid) < 8:
        raise ValueError(f"Need >=32 train and >=8 validation rows; got {len(train)}/{len(valid)}")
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
    ap.add_argument("--dataset",required=True); ap.add_argument("--move-costs")
    ap.add_argument("--output",default="training/artifacts/sbnnue3-float.npz")
    ap.add_argument("--epochs",type=int,default=20); ap.add_argument("--batch-size",type=int,default=64)
    ap.add_argument("--seed",type=int,default=7); ap.add_argument("--learning-rate",type=float,default=0.0005)
    ap.add_argument("--wdl-lambda",type=float,default=0.25)
    a=ap.parse_args()
    if a.epochs<1 or a.batch_size<1 or not 0<=a.wdl_lambda<=1: ap.error("invalid training options")
    tr,va=load_dataset(a.dataset,a.move_costs,a.wdl_lambda)
    print(f"Loaded SBNNUE3 rows: train={len(tr[0])}, validation={len(va[0])}",flush=True)
    fb,fw,ow,bias=train(tr,va,a.epochs,a.batch_size,a.seed,a.learning_rate)
    out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    np.savez(out,feature_bias=fb,feature_weights=fw,output_weights=ow,output_bias=np.asarray(bias,np.float32))
    print(f"Saved float checkpoint: {out}",flush=True)

if __name__=="__main__": main()
