"""Train Shadowbot's original compact NNUE network from offline teacher positions.

Binary format: SBNNUE1\0, uint32 input/hidden sizes, then little-endian float32
W1[input,hidden], b1[hidden], W2[hidden], b2. Features are side-to-move
relative piece-square planes; this is Shadowbot-owned code, not imported NNUE.
"""
import argparse
import json
import struct
from pathlib import Path

import numpy as np

MAGIC = b"SBNNUE1\0"
INPUTS, HIDDEN = 768, 32


def encode_fen(fen):
    import chess
    board = chess.Board(fen)
    x = np.zeros(INPUTS, dtype=np.float32)
    flip = board.turn == chess.BLACK
    for square, piece in board.piece_map().items():
        color_plane = (0 if piece.color == board.turn else 6) + piece.piece_type - 1
        oriented = square ^ (56 if flip else 0)
        x[color_plane * 64 + oriented] = 1.0
    return x


def train(data_path, output_path, epochs=24, seed=20261203):
    records = json.loads(Path(data_path).read_text(encoding="utf-8"))
    records = [r for r in records if isinstance(r, dict) and "fen" in r and "teacher_cp_white" in r]
    if len(records) < 20:
        raise ValueError(f"NNUE needs at least 20 teacher positions; got {len(records)}")
    x = np.stack([encode_fen(r["fen"]) for r in records])
    # Scores are converted to side-to-move perspective, then smoothly bounded.
    y_cp = np.asarray([r["teacher_cp_white"] * (1 if __import__("chess").Board(r["fen"]).turn else -1)
                       for r in records], dtype=np.float32)
    y = np.tanh(y_cp / 1200.0).reshape(-1, 1)
    rng = np.random.default_rng(seed)
    w1 = rng.normal(0, 0.025, (INPUTS, HIDDEN)).astype(np.float32)
    b1 = np.zeros(HIDDEN, np.float32)
    w2 = rng.normal(0, 0.025, (HIDDEN, 1)).astype(np.float32)
    b2 = np.zeros(1, np.float32)
    params = [w1, b1, w2, b2]
    m = [np.zeros_like(p) for p in params]
    v = [np.zeros_like(p) for p in params]
    lr, beta1, beta2, step = 0.001, 0.9, 0.999, 0
    batch_size = min(128, len(x))
    for epoch in range(epochs):
        order = rng.permutation(len(x))
        for start in range(0, len(x), batch_size):
            ids = order[start:start + batch_size]
            xb, yb = x[ids], y[ids]
            hpre = xb @ w1 + b1
            h = np.maximum(hpre, 0)
            pred = np.tanh(h @ w2 + b2)
            d = (2.0 / len(ids)) * (pred - yb) * (1.0 - pred * pred)
            grads = [xb.T @ ((d @ w2.T) * (hpre > 0)),
                     np.sum((d @ w2.T) * (hpre > 0), axis=0),
                     h.T @ d, np.sum(d, axis=0)]
            step += 1
            for i, (p, g) in enumerate(zip(params, grads)):
                m[i] = beta1 * m[i] + (1 - beta1) * g
                v[i] = beta2 * v[i] + (1 - beta2) * (g * g)
                mh = m[i] / (1 - beta1 ** step)
                vh = v[i] / (1 - beta2 ** step)
                p -= lr * mh / (np.sqrt(vh) + 1e-8)
        print(f"NNUE epoch {epoch + 1}/{epochs}: mse={float(np.mean((np.tanh(np.maximum(x @ w1 + b1, 0) @ w2 + b2) - y) ** 2)):.6f}")
    with open(output_path, "wb") as f:
        f.write(MAGIC)
        f.write(struct.pack("<II", INPUTS, HIDDEN))
        for array in params:
            f.write(np.asarray(array, dtype="<f4").tobytes(order="C"))
    print(f"Saved original Shadowbot NNUE: {output_path}; positions={len(records)}; hidden={HIDDEN}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="teacher-training.json")
    parser.add_argument("--output", default="nnue.bin")
    parser.add_argument("--epochs", type=int, default=24)
    args = parser.parse_args()
    train(args.data, args.output, args.epochs)
