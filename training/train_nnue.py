#!/usr/bin/env python3
"""Train Shadowbot's compact NNUE from Stockfish, Lc0 and Reckless UCI teachers.

Usage:
  python train_nnue.py games.pgn --output shadowbot.nnue
Set STOCKFISH_ENGINE_PATH, LC0_ENGINE_PATH, RECKLESS_ENGINE_PATH.
For Lc0 also set LC0_WEIGHTS_PATH to a compatible network file.
"""
import argparse
import os
import random
import struct
import sys

import chess
import chess.engine
import chess.pgn
import numpy as np

INPUTS, HIDDEN = 768, 32
TEACHERS = (
    ("stockfish", "STOCKFISH_ENGINE_PATH", 0.50),
    ("lc0", "LC0_ENGINE_PATH", 0.30),
    ("reckless", "RECKLESS_ENGINE_PATH", 0.20),
)


def features(board):
    x = np.zeros(INPUTS, dtype=np.float32)
    white_view = board.turn == chess.WHITE
    for sq, piece in board.piece_map().items():
        own = piece.color == board.turn
        oriented = sq if white_view else (sq ^ 56)
        idx = ((0 if own else 6) + piece.piece_type - 1) * 64 + oriented
        x[idx] = 1.0
    return x


def open_teachers():
    engines = []
    for name, env, weight in TEACHERS:
        path = os.environ.get(env)
        if not path:
            raise RuntimeError(f"Missing {env}: configure the {name} UCI executable.")
        engine = chess.engine.SimpleEngine.popen_uci(path)
        if name == "lc0":
            weights = os.environ.get("LC0_WEIGHTS_PATH")
            if weights:
                engine.configure({"WeightsFile": weights})
        engines.append((name, weight, engine))
        print(f"Teacher ready: {name} ({weight:.0%})", flush=True)
    return engines


def collect(pgn_path, engines, depth, limit):
    xs, ys, sample_weights = [], [], []
    skipped_material = skipped_tactical = skipped_eval = 0
    with open(pgn_path, encoding="utf-8", errors="replace") as pgn:
        while len(xs) < limit:
            game = chess.pgn.read_game(pgn)
            if game is None:
                break
            board = game.board()
            nodes = list(game.mainline())
            if not nodes:
                continue
            result = game.headers.get("Result")
            game_result_white = {"1-0": 1.0, "0-1": -1.0,
                                 "1/2-1/2": 0.0}.get(result)
            stride = max(1, len(nodes) // 32)
            for index, node in enumerate(nodes):
                if index % stride == 0 and len(xs) < limit:
                    piece_count = len(board.piece_map())
                    if not 14 <= piece_count <= 28:
                        skipped_material += 1
                    elif board.is_check() or board.is_capture(node.move) or board.gives_check(node.move):
                        skipped_tactical += 1
                    else:
                        scores = []
                        for name, weight, engine in engines:
                            info = engine.analyse(board, chess.engine.Limit(depth=depth))
                            score = info["score"].pov(board.turn).score(mate_score=10000)
                            if score is not None:
                                scores.append((weight, float(np.clip(score, -1500, 1500))))
                        if len(scores) == len(engines):
                            total = sum(w for w, _ in scores)
                            consensus = sum(w * score for w, score in scores) / total
                            if abs(consensus) > 800:
                                skipped_eval += 1
                            else:
                                teacher_values = np.asarray([score for _, score in scores], dtype=np.float32)
                                disagreement = float(np.std(teacher_values))
                                # Consensus confidence lowers the influence of positions
                                # where the three independent teachers strongly disagree.
                                confidence = max(0.25, 1.0 / (1.0 + disagreement / 250.0))
                                target = consensus
                                if game_result_white is not None:
                                    outcome_for_turn = game_result_white if board.turn == chess.WHITE else -game_result_white
                                    outcome_cp = outcome_for_turn * 250.0
                                    target = 0.85 * consensus + 0.15 * outcome_cp
                                xs.append(features(board))
                                ys.append(float(np.clip(target, -800, 800)))
                                sample_weights.append(confidence)
                board.push(node.move)
                if len(xs) >= limit:
                    break
    if len(xs) < 32:
        raise RuntimeError(f"Only collected {len(xs)} balanced middlegame positions; provide more PGN games.")
    print(f"Training filters: material={skipped_material}, tactical={skipped_tactical}, "
          f"outside_eval={skipped_eval}; accepted={len(xs)}", flush=True)
    return (np.asarray(xs, dtype=np.float32), np.asarray(ys, dtype=np.float32),
            np.asarray(sample_weights, dtype=np.float32))


def train(x, y, sample_weights, epochs, seed):
    rng = np.random.default_rng(seed)
    w1 = rng.normal(0, 0.025, (INPUTS, HIDDEN)).astype(np.float32)
    b1 = np.zeros(HIDDEN, dtype=np.float32)
    w2 = rng.normal(0, 0.02, HIDDEN).astype(np.float32)
    b2 = np.float32(y.mean())
    # Normalize targets to keep stable gradients, then restore centipawns.
    scale = max(100.0, float(np.std(y)))
    target = (y - b2) / scale
    lr = 0.008
    for epoch in range(epochs):
        order = rng.permutation(len(x))
        losses = []
        for start in range(0, len(x), 128):
            ids = order[start:start + 128]
            xb, yb = x[ids], target[ids]
            wb = sample_weights[ids]
            wb = wb / max(1e-6, float(np.mean(wb)))
            z = xb @ w1 + b1
            h = np.maximum(z, 0.0)
            pred = h @ w2
            err = pred - yb
            loss = float(np.sum(wb * err * err) / np.sum(wb))
            losses.append(loss)
            grad = (2.0 / np.sum(wb)) * wb * err
            gw2 = h.T @ grad
            gb2 = grad.sum()
            gh = grad[:, None] * w2[None, :]
            gz = gh * (z > 0)
            gw1 = xb.T @ gz
            gb1 = gz.sum(axis=0)
            w2 -= lr * gw2
            b2n = gb2
            w1 -= lr * gw1
            b1 -= lr * gb1
            # The output bias is kept in centipawns below; train only the
            # normalized network's residual bias as a scalar correction.
            b2 -= lr * scale * float(b2n) * 0.0
        print(f"epoch {epoch + 1}/{epochs} mse={np.mean(losses):.5f}", flush=True)
    # Restore centipawn scale in the output layer.
    w2 *= scale
    output_bias = int(round(float(np.mean(y) - np.mean(np.maximum(x @ w1 + b1, 0) @ w2))))
    return w1, b1, w2, output_bias


def save_network(path, params):
    w1, b1, w2, output_bias = params
    # Runtime uses 8-bit clipped ReLU activations and fixed-point weights.
    q_w1 = np.clip(np.rint(w1 * 256), -32768, 32767).astype("<i2")
    q_b1 = np.clip(np.rint(b1), -128, 127).astype("<i2")
    q_w2 = np.clip(np.rint(w2 * 256), -32768, 32767).astype("<i2")
    with open(path, "wb") as f:
        f.write(b"SBNNUE1\0")
        f.write(struct.pack("<IIi", INPUTS, HIDDEN, output_bias))
        f.write(q_b1.tobytes())
        f.write(q_w1.tobytes(order="C"))
        f.write(q_w2.tobytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pgn")
    ap.add_argument("--output", default="shadowbot.nnue")
    ap.add_argument("--depth", type=int, default=8)
    ap.add_argument("--positions", type=int, default=20000)
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    engines = open_teachers()
    try:
        x, y, sample_weights = collect(args.pgn, engines, args.depth, args.positions)
        print(f"Collected {len(x)} balanced positions from all three teachers.", flush=True)
        params = train(x, y, sample_weights, args.epochs, args.seed)
        save_network(args.output, params)
        print(f"Saved trained NNUE: {args.output}", flush=True)
    finally:
        for _, _, engine in engines:
            engine.quit()


if __name__ == "__main__":
    main()
