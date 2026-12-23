#!/usr/bin/env python3
"""Train the original SBNNUE2 10-bucket 7680x256x32x1 network.

Input is the stratified JSONL emitted by build_teacher_dataset.py. Scores are
teacher consensus blended with game WDL in probability space.
"""
from __future__ import annotations
import argparse, json, math, struct
from pathlib import Path
import numpy as np
import chess

INPUTS, BUCKETS, FEATURES, ACC, HIDDEN = 768, 10, 7680, 256, 32
PIECES = 32


def king_bucket(board, color):
    sq = board.king(color)
    if sq is None:
        return 0
    rank, file = chess.square_rank(sq), chess.square_file(sq)
    edge_file = min(file, 7 - file)
    return min(4, rank * 5 // 8) * 2 + int(edge_file >= 2)


def feature_indices(board):
    # Perspective order matches C++: side-to-move accumulator, then opponent.
    out = np.full((2, PIECES), -1, dtype=np.int32)
    perspectives = (board.turn, not board.turn)
    for view, perspective in enumerate(perspectives):
        bucket = king_bucket(board, perspective)
        king = board.king(perspective)
        mirror = king is not None and chess.square_file(king) >= 4
        slot = 0
        for sq, piece in board.piece_map().items():
            file = chess.square_file(sq)
            if mirror:
                file = 7 - file
            rank = chess.square_rank(sq)
            relative = 0 if piece.color == perspective else 6
            idx = bucket * INPUTS + (relative + piece.piece_type - 1) * 64 + rank * 8 + file
            out[view, slot] = idx
            slot += 1
    return out


def blended_target(row, board, wdl_lambda):
    stm_cp = float(row["consensus_cp"]) * (1 if board.turn == chess.WHITE else -1)
    p_teacher = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, stm_cp / 400.0))))
    result = row.get("result")
    if result is None:
        p_wdl = 0.5
    else:
        stm_result = float(result) * (1 if board.turn == chess.WHITE else -1)
        p_wdl = (stm_result + 1.0) / 2.0
    p = wdl_lambda * p_wdl + (1.0 - wdl_lambda) * p_teacher
    p = min(0.9975, max(0.0025, p))
    return 400.0 * math.log(p / (1.0 - p))


def load_rows(path, wdl_lambda, move_costs=None, move_results_path=None):
    train, valid = [], []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        board = chess.Board(row["fen"])
        idx = feature_indices(board)
        target = blended_target(row, board, wdl_lambda)
        tags = set(row.get("strata", []))
        weight = 1.0
        if "closed_pawn_middlegame" in tags: weight *= 1.35
        if "dynamic_king_attack" in tags: weight *= 1.35
        if "complex_endgame" in tags: weight *= 1.20
        if "tactical" in tags: weight *= 1.25
        item = (idx, target, weight)
        (valid if row.get("split") == "validation" else train).append(item)

    # Import the published FEN -> move -> {wins, draws, losses} memory.
    # Counts are interpreted from the perspective of the side that played
    # the recorded move. The resulting position is labelled from White's POV.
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
                # The published learning book uses canonical four-field FEN keys.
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
            except Exception:
                continue
            for uci, counts in moves.items():
                if not isinstance(counts, dict):
                    continue
                try:
                    move = chess.Move.from_uci(uci)
                    if move not in before.legal_moves:
                        continue
                    wins = max(0, int(counts.get("w", 0)))
                    draws = max(0, int(counts.get("d", 0)))
                    losses = max(0, int(counts.get("l", 0)))
                    total = wins + draws + losses
                    if total <= 0:
                        continue
                    mover_is_white = before.turn == chess.WHITE
                    mover_score = (wins + 0.5 * draws) / total
                    after = before.copy()
                    after.push(move)
                    stm_score = 1.0 - mover_score
                    white_score = stm_score if after.turn == chess.WHITE else 1.0 - stm_score
                    clipped = min(0.9975, max(0.0025, white_score))
                    white_cp = 400.0 * math.log(clipped / (1.0 - clipped))
                    result_white = 2.0 * white_score - 1.0
                    digest = hashlib.sha256((fen + "|" + uci).encode("utf-8")).digest()
                    split = "validation" if int.from_bytes(digest[:8], "big") % 100 < 20 else "train"
                    # sqrt-count weighting limits domination by popular opening moves.
                    weight = min(4.0, max(1.0, math.sqrt(total) / 4.0))
                    item = (feature_indices(after), white_cp, weight)
                    (valid if split == "validation" else train).append(item)
                    memory_count += 1
                except (ValueError, TypeError, OverflowError):
                    continue
        print(f"Loaded {memory_count} move-memory training positions from {move_results_path}", flush=True)

    move_count = 0
    if move_costs:
        for line in Path(move_costs).read_text(encoding="utf-8").splitlines():
            if not line.strip(): continue
            move = json.loads(line)
            board = chess.Board(move["after_fen"])
            idx = feature_indices(board)
            stm_cp = -int(move["evaluation_after_cp"])  # post-move side to move is the opponent
            tags = ["move_cost"]
            item = (idx, float(stm_cp), 1.5 if move["cost_cp"] >= 100 else 1.2)
            (valid if move.get("split") == "validation" else train).append(item)
            move_count += 1
    print(f"Loaded {move_count} per-move post-move training positions", flush=True)
    if len(train) < 32 or len(valid) < 8:
        raise ValueError(f"Need >=32 train and >=8 validation positions; got {len(train)}/{len(valid)}")
    def arrays(rows):
        return (np.stack([x[0] for x in rows]),
                np.asarray([x[1] for x in rows], dtype=np.float32),
                np.asarray([x[2] for x in rows], dtype=np.float32))
    return arrays(train), arrays(valid)


def forward(indices, params):
    fb, fw, hb, hw, fwout, outbias = params
    batch = len(indices)
    accs = []
    for view in range(2):
        acc = np.broadcast_to(fb, (batch, ACC)).copy()
        for slot in range(PIECES):
            ids = indices[:, view, slot]
            mask = ids >= 0
            if np.any(mask):
                acc[mask] += fw[ids[mask]]
        accs.append(np.clip(acc, 0, 127))
    x = np.concatenate(accs, axis=1)
    z = (x @ hw + hb) / 64.0
    h = np.clip(np.maximum(z, 0.0), 0, 127)
    pred = (h @ fwout) / 256.0 + outbias
    return pred, (x, z, h)


def train(train_data, valid_data, epochs, seed, batch_size, checkpoint_path=None):
    import os
    import pickle
    import tempfile

    rng = np.random.default_rng(seed)
    (x, y, sw), (vx, vy, vsw) = train_data, valid_data
    y_norm, vy_norm = y / 400.0, vy / 400.0
    fb = np.full(ACC, 10.0, dtype=np.float32)
    fw = rng.normal(0.0, 0.25, (FEATURES, ACC)).astype(np.float32)
    hb = np.zeros(HIDDEN, dtype=np.float32)
    hw = rng.normal(0.0, 2.0, (ACC * 2, HIDDEN)).astype(np.float32)
    fwout = rng.normal(0.0, 2.0, HIDDEN).astype(np.float32)
    outbias = np.float32(np.average(y_norm, weights=sw))

    # Sparse-row Adam for the 7680x256 feature table; dense Adam for the small
    # hidden/output layers. Only active feature rows are updated per minibatch.
    m_fb, v_fb = np.zeros_like(fb), np.zeros_like(fb)
    m_fw, v_fw = np.zeros_like(fw), np.zeros_like(fw)
    m_hb, v_hb = np.zeros_like(hb), np.zeros_like(hb)
    m_hw, v_hw = np.zeros_like(hw), np.zeros_like(hw)
    m_out, v_out = np.zeros_like(fwout), np.zeros_like(fwout)
    m_bias = np.float32(0.0); v_bias = np.float32(0.0)
    step = 0
    beta1, beta2, eps = 0.9, 0.999, 1e-8

    best_val = float("inf")
    best_params = None
    stale_epochs = 0
    start_epoch = 0
    checkpoint = Path(checkpoint_path) if checkpoint_path else None

    if checkpoint and checkpoint.is_file():
        with checkpoint.open("rb") as stream:
            state = pickle.load(stream)
        fb, fw, hb, hw, fwout, outbias = state["params"]
        (m_fb, v_fb, m_fw, v_fw, m_hb, v_hb, m_hw, v_hw,
         m_out, v_out, m_bias, v_bias) = state["optimizer"]
        step = state["step"]
        best_val = state["best_val"]
        best_params = state["best_params"]
        stale_epochs = state["stale_epochs"]
        start_epoch = state["epoch"]
        rng.bit_generator.state = state["rng_state"]
        print(f"Resuming NNUE training from completed epoch {start_epoch}/{epochs}", flush=True)

    def adam(param, m, v, grad, lr, t):
        m *= beta1
        m += (1.0 - beta1) * grad
        v *= beta2
        v += (1.0 - beta2) * grad * grad
        mh = m / (1.0 - beta1 ** t)
        vh = v / (1.0 - beta2 ** t)
        param -= lr * mh / (np.sqrt(vh) + eps)

    def save_checkpoint(completed_epoch):
        if checkpoint is None:
            return
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        state = {
            "epoch": completed_epoch,
            "params": (fb, fw, hb, hw, fwout, outbias),
            "optimizer": (m_fb, v_fb, m_fw, v_fw, m_hb, v_hb,
                          m_hw, v_hw, m_out, v_out, m_bias, v_bias),
            "step": step,
            "best_val": best_val,
            "best_params": best_params,
            "stale_epochs": stale_epochs,
            "rng_state": rng.bit_generator.state,
        }
        fd, temp_name = tempfile.mkstemp(prefix=checkpoint.name + ".", suffix=".tmp",
                                         dir=checkpoint.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                pickle.dump(state, stream, protocol=pickle.HIGHEST_PROTOCOL)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_name, checkpoint)
        finally:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass

    patience = 5
    for epoch in range(start_epoch, epochs):
        order = rng.permutation(len(x))
        losses = []
        for start in range(0, len(order), batch_size):
            ids = order[start:start + batch_size]
            xb, yb, wb = x[ids], y_norm[ids], sw[ids]
            wb = wb / max(1e-6, float(wb.mean()))
            pred, (features, z, h) = forward(xb, (fb, fw, hb, hw, fwout, outbias))
            err = pred - yb
            losses.append(float(np.sum(wb * err * err) / np.sum(wb)))
            d = (2.0 / np.sum(wb)) * wb * err
            g_out = float(d.sum())
            g_fwout = (h.T @ d) / 256.0
            g_h = d[:, None] * fwout[None, :] / 256.0
            g_z = g_h * ((z > 0.0) & (z < 127.0)) / 64.0
            g_hw = features.T @ g_z
            g_hb = g_z.sum(axis=0)
            g_features = g_z @ hw.T
            g_acc = g_features[:, :ACC] + g_features[:, ACC:]

            active = xb[xb >= 0]
            unique = np.unique(active)
            if unique.size:
                lookup = {int(v): i for i, v in enumerate(unique)}
                g_rows = np.zeros((len(unique), ACC), dtype=np.float32)
                for view in range(2):
                    for slot in range(PIECES):
                        fids = xb[:, view, slot]
                        mask = fids >= 0
                        if np.any(mask):
                            row_ids = np.fromiter((lookup[int(v)] for v in fids[mask]),
                                                  dtype=np.int32, count=int(mask.sum()))
                            np.add.at(g_rows, row_ids, g_acc[mask])
                m_fw[unique] = beta1 * m_fw[unique] + (1-beta1) * g_rows
                v_fw[unique] = beta2 * v_fw[unique] + (1-beta2) * g_rows * g_rows
            step += 1
            mhat = m_fw[unique] / (1-beta1**step) if unique.size else None
            vhat = v_fw[unique] / (1-beta2**step) if unique.size else None
            if unique.size:
                fw[unique] -= 0.02 * mhat / (np.sqrt(vhat) + eps)
            adam(fb, m_fb, v_fb, g_acc.sum(axis=0), 0.02, step)
            adam(hw, m_hw, v_hw, g_hw, 0.003, step)
            adam(hb, m_hb, v_hb, g_hb, 0.003, step)
            adam(fwout, m_out, v_out, g_fwout, 0.01, step)
            mb = beta1 * m_bias + (1-beta1) * g_out
            vb = beta2 * v_bias + (1-beta2) * g_out * g_out
            m_bias, v_bias = np.float32(mb), np.float32(vb)
            outbias -= np.float32(0.01 * (m_bias/(1-beta1**step)) /
                                  (math.sqrt(float(v_bias/(1-beta2**step))) + eps))
            np.clip(fw, -16, 16, out=fw)
            np.clip(fb, -128, 127, out=fb)
            np.clip(hw, -127, 127, out=hw)
            np.clip(fwout, -80, 80, out=fwout)
        pred, _ = forward(vx, (fb, fw, hb, hw, fwout, outbias))
        val_mse = float(np.average((pred * 400.0 - vy) ** 2, weights=vsw))
        print(f"epoch {epoch+1}/{epochs} train_mse={np.mean(losses)*160000:.1f} validation_mse={val_mse:.1f}", flush=True)
        if val_mse < best_val:
            best_val = val_mse
            best_params = (fb.copy(), fw.copy(), hb.copy(), hw.copy(),
                           fwout.copy(), float(outbias * 400.0))
            stale_epochs = 0
        else:
            stale_epochs += 1
        save_checkpoint(epoch + 1)
        if stale_epochs >= patience:
            print(f"Early stopping after {patience} epochs without validation improvement; "
                  f"restoring best validation MSE {best_val:.1f}.", flush=True)
            break
    if best_params is None:
        raise RuntimeError("Training completed without a valid checkpoint")
    return best_params

def export_network(path, params):
    fb, fw, hb, hw, fwout, outbias = params
    q_fb = np.clip(np.rint(fb), -32768, 32767).astype("<i2")
    q_fw = np.clip(np.rint(fw), -32768, 32767).astype("<i2")
    q_hb = np.clip(np.rint(hb), -2147483648, 2147483647).astype("<i4")
    q_hw = np.clip(np.rint(hw), -128, 127).astype("i1")
    q_final = np.clip(np.rint(fwout * 400.0), -32768, 32767).astype("<i2")
    output_bias = int(np.clip(round(outbias), -2147483648, 2147483647))
    final_bias = 0
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.write(b"SBNNUE2\0")
        f.write(struct.pack("<IIIIi", FEATURES, ACC, HIDDEN, 1, output_bias))
        f.write(q_fb.tobytes())
        f.write(q_fw.tobytes(order="C"))
        f.write(q_hb.tobytes())
        f.write(q_hw.tobytes(order="C"))
        f.write(struct.pack("<i", final_bias))
        f.write(q_final.tobytes())
    expected = 8 + 20 + ACC*2 + FEATURES*ACC*2 + HIDDEN*4 + ACC*2*HIDDEN + 4 + HIDDEN*2
    if path.stat().st_size != expected:
        raise RuntimeError(f"SBNNUE2 size mismatch: {path.stat().st_size} != {expected}")
    print(f"Exported SBNNUE2: {path} ({path.stat().st_size:,} bytes)", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--move-costs", default=None, help="Optional per-ply coach analysis JSONL")
    ap.add_argument("--move-results", default=None, help="Published FEN/move WDL memory JSON")
    ap.add_argument("--output", default="training/artifacts/shadowbot-sbnnue2.nnue")
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--batch-size", type=int, default=128)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--checkpoint", default=None, help="Atomic per-epoch resume checkpoint")
    ap.add_argument("--wdl-lambda", type=float, default=0.25)
    args = ap.parse_args()
    if not 0.0 <= args.wdl_lambda <= 1.0: ap.error("--wdl-lambda must be in [0,1]")
    train_data, valid_data = load_rows(args.dataset, args.wdl_lambda, args.move_costs, args.move_results)
    print(f"Loaded stratified dataset: train={len(train_data[0])}, validation={len(valid_data[0])}", flush=True)
    params = train(train_data, valid_data, args.epochs, args.seed, args.batch_size, args.checkpoint)
    export_network(args.output, params)


if __name__ == "__main__":
    main()
