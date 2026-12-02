#!/usr/bin/env python3
"""Train Shadowbot's original small NNUE from offline UCI teacher evaluations.

The generated .nnue file is Shadowbot's own SBNNUE1 format, not Stockfish's.
Requires numpy and python-chess. A teacher engine is used only while training.
"""
from __future__ import annotations

import argparse
import random
import struct
from pathlib import Path

import chess
import chess.engine
import chess.pgn
import numpy as np

INPUTS, HIDDEN = 768, 32
MAGIC = b"SBNNUE1\0"


def features(board: chess.Board) -> np.ndarray:
    x = np.zeros(INPUTS, dtype=np.float32)
    for square, piece in board.piece_map().items():
        color = 0 if piece.color == chess.WHITE else 1
        piece_type = piece.piece_type - 1  # pawn..king => 0..5
        oriented = square if color == 0 else square ^ 56
        x[(color * 6 + piece_type) * 64 + oriented] = 1.0
    return x


def collect(pgn_path: Path, teacher_path: str, depth: int, limit: int):
    samples, labels = [], []
    engine = chess.engine.SimpleEngine.popen_uci(teacher_path, timeout=120)
    try:
        with pgn_path.open("r", encoding="utf-8", errors="replace") as source:
            while len(samples) < limit:
                game = chess.pgn.read_game(source)
                if game is None:
                    break
                board = game.board()
                for move in game.mainline_moves():
                    if len(samples) >= limit:
                        break
                    if board.is_valid() and not board.is_game_over():
                        info = engine.analyse(board, chess.engine.Limit(depth=depth))
                        score = info["score"].pov(chess.WHITE).score(mate_score=2000)
                        if score is not None:
                            samples.append(features(board))
                            labels.append(float(np.clip(score, -1500, 1500)))
                    board.push(move)
    finally:
        engine.quit()
    if len(samples) < 100:
        raise RuntimeError(f"Need at least 100 teacher positions; collected {len(samples)}")
    return np.stack(samples), np.asarray(labels, dtype=np.float32)


def train(x: np.ndarray, y: np.ndarray, epochs: int, seed: int):
    rng = np.random.default_rng(seed)
    n = len(x)
    order = np.arange(n)
    w1 = rng.normal(0, 0.035, (INPUTS, HIDDEN)).astype(np.float32)
    b1 = np.zeros(HIDDEN, dtype=np.float32)
    w2 = rng.normal(0, 0.25, HIDDEN).astype(np.float32)
    b2 = np.asarray([float(y.mean())], dtype=np.float32)
    params = [w1, b1, w2, b2]
    m = [np.zeros_like(p) for p in params]
    v = [np.zeros_like(p) for p in params]
    step, lr, batch = 0, 0.003, min(64, n)

    split = max(1, int(n * 0.9))
    for epoch in range(epochs):
        rng.shuffle(order)
        for start in range(0, split, batch):
            ids = order[start:min(start + batch, split)]
            xb, yb = x[ids], y[ids]
            z1 = xb @ w1 + b1
            h = np.clip(z1, 0.0, 1.0)
            pred = h @ w2 + b2[0]
            error = np.clip(pred - yb, -400.0, 400.0)
            grad_out = (2.0 / len(ids)) * error
            gw2 = h.T @ grad_out
            gb2 = np.asarray([grad_out.sum()], dtype=np.float32)
            gh = grad_out[:, None] * w2[None, :]
            gz = gh * ((z1 > 0.0) & (z1 < 1.0))
            gw1 = xb.T @ gz
            gb1 = gz.sum(axis=0)
            grads = [gw1, gb1, gw2, gb2]
            step += 1
            for i, (p, g) in enumerate(zip(params, grads)):
                m[i] = 0.9 * m[i] + 0.1 * g
                v[i] = 0.999 * v[i] + 0.001 * (g * g)
                mh = m[i] / (1.0 - 0.9 ** step)
                vh = v[i] / (1.0 - 0.999 ** step)
                p -= lr * mh / (np.sqrt(vh) + 1e-8)
        if epoch in (0, epochs // 2, epochs - 1):
            z = np.clip(x[split:] @ w1 + b1, 0.0, 1.0)
            val_pred = z @ w2 + b2[0]
            val_mae = float(np.mean(np.abs(val_pred - y[split:]))) if split < n else 0.0
            print(f"epoch {epoch + 1}/{epochs}: validation MAE {val_mae:.1f} cp")
    return w1, b1, w2, float(b2[0])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pgn", required=True)
    parser.add_argument("--teacher-engine", required=True)
    parser.add_argument("--depth", type=int, default=10)
    parser.add_argument("--max-positions", type=int, default=5000)
    parser.add_argument("--epochs", type=int, default=80)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--output", default="shadowbot.nnue")
    args = parser.parse_args()
    x, y = collect(Path(args.pgn), args.teacher_engine, args.depth, args.max_positions)
    print(f"Collected {len(x)} positions; teacher target mean={y.mean():.1f} cp")
    w1, b1, w2, b2 = train(x, y, args.epochs, args.seed)
    output = Path(args.output)
    with output.open("wb") as f:
        f.write(struct.pack("<8sII", MAGIC, INPUTS, HIDDEN))
        for array in (w1, b1, w2):
            f.write(np.asarray(array, dtype="<f4").tobytes(order="C"))
        f.write(struct.pack("<f", b2))
    print(f"Saved Shadowbot NNUE: {output} ({output.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
