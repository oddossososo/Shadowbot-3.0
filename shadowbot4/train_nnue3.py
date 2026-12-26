#!/usr/bin/env python3
"""Offline trainer for the isolated SBNNUE3 32-bucket clipped-pair network."""
from __future__ import annotations
import argparse, json, math, os, time
from pathlib import Path
import numpy as np
import chess
try:
    import torch
    from torch import nn
except ImportError:
    torch = None
    nn = None

INPUTS, BUCKETS, FEATURES, ACC, OUT, HEADS = 768, 32, 24576, 1536, 1536, 8
# The C++ pairwise layer splits each 1536-value perspective accumulator in half.
PERSPECTIVE_OUTPUTS = OUT // 2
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


def mirrored_board(board: chess.Board) -> chess.Board:
    """Horizontally mirror a position for symmetry-consistency training."""
    mirrored = chess.Board(None)
    for square, piece in board.piece_map().items():
        target = chess.square(7 - chess.square_file(square), chess.square_rank(square))
        mirrored.set_piece_at(target, piece)
    mirrored.turn = board.turn
    mirrored.castling_rights = 0
    mirrored.ep_square = None
    mirrored.halfmove_clock = board.halfmove_clock
    mirrored.fullmove_number = board.fullmove_number
    return mirrored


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
    """Return Shadowbot's blended white-perspective CP target as side-to-move CP."""
    if "target_cp" in row:
        value = float(row["target_cp"])
        if not math.isfinite(value) or not -12000.0 <= value <= 12000.0:
            raise ValueError("target_cp must be finite and within engine score bounds")
        return value if board.turn == chess.WHITE else -value
    result = float(row["result"])
    if not -1.0 <= result <= 1.0:
        raise ValueError("result must be in [-1, 1]")
    return 400.0 * result * (1 if board.turn else -1)


def load_dataset(path: str, move_results_path: str | None = None):
    train, valid = [], []
    seen_games = set()
    def add(row, board):
        source = row.get("source")
        if source != "shadowbot4-selfplay":
            raise ValueError("Rejected row: source must be exactly shadowbot4-selfplay")
        if any(key in row for key in ("consensus_cp", "teacher", "teacher_cp", "external_cp", "stockfish_cp")):
            raise ValueError("Rejected external-engine or teacher-labelled row")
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
        item = (feature_indices(board), feature_indices(mirrored_board(board)),
                target_cp(row, board), weight, board.turn,
                min(HEADS-1, max(0, (len(board.piece_map())-2)//4)))
        (valid if row.get("split") == "validation" else train).append(item)
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        if not raw.strip(): continue
        row = json.loads(raw)
        board = chess.Board(row["fen"])
        if not board.is_valid(): raise ValueError("Invalid FEN in self-play dataset: "+row["fen"])
        add(row, board)
    if move_results_path:
        raise ValueError("move-memory labels are disabled; only pure shadowbot4-selfplay rows are accepted")
    if len(train) < 32 or len(valid) < 8:
        raise ValueError(f"Need >=32 train and >=8 validation positions in pure self-play; got {len(train)}/{len(valid)}")
    print(f"Verified source=self-play games={len(seen_games)}", flush=True)
    def pack(rows):
        return (np.stack([x[0] for x in rows]), np.stack([x[1] for x in rows]),
                np.asarray([x[2] for x in rows],np.float32),
                np.asarray([x[3] for x in rows],np.float32),
                np.asarray([x[4] for x in rows],np.bool_),
                np.asarray([x[5] for x in rows],np.int32))
    return pack(train), pack(valid)


if nn is not None:
    def _ste_quantize(value, low, high):
        """Integer-grid forward pass with a straight-through training gradient."""
        quantized = torch.round(torch.clamp(value, low, high))
        return value + (quantized - value).detach()

    class SNN3Model(nn.Module):
        """Training graph mirrors nnue3.cpp byte-for-byte at inference boundaries."""
        def __init__(self, initial_bias=0.0):
            super().__init__()
            self.feature_bias = nn.Parameter(torch.full((ACC,), 12.0, dtype=torch.float32))
            self.feature_weights = nn.Embedding(FEATURES, ACC)
            nn.init.normal_(self.feature_weights.weight, mean=0.0, std=0.5)
            self.output_weights = nn.Parameter(torch.empty(HEADS, OUT, dtype=torch.float32))
            nn.init.normal_(self.output_weights, mean=0.0, std=1.0)
            self.output_bias = nn.Parameter(torch.tensor(float(initial_bias), dtype=torch.float32))

        def forward(self, ids, turns, buckets):
            mask = ids >= 0
            safe_ids = ids.clamp_min(0)
            feature_bias = _ste_quantize(self.feature_bias, -32768, 32767)
            feature_weights = _ste_quantize(self.feature_weights.weight, -32768, 32767)
            features = torch.nn.functional.embedding(safe_ids, feature_weights)
            features = features * mask.unsqueeze(-1)
            raw_acc = feature_bias + features.sum(dim=2)
            # C++ stores each refreshed accumulator as signed int16 before activation.
            acc = _ste_quantize(raw_acc, -32768, 32767)
            acc = torch.clamp(acc, 0, QA)

            stm = torch.where(turns, 0, 1)
            rows = torch.arange(ids.shape[0], device=ids.device)
            side_to_move = acc[rows, stm]
            other_side = acc[rows, 1 - stm]

            # C++ pairwise() computes (a[i] * a[i+768]) >> 8 separately
            # for each perspective, then concatenates STM and non-STM vectors.
            def pairwise_perspective(values):
                first = values[:, :PERSPECTIVE_OUTPUTS]
                second = values[:, PERSPECTIVE_OUTPUTS:]
                return torch.floor((first * second) / 256.0)

            pair = torch.cat((pairwise_perspective(side_to_move),
                              pairwise_perspective(other_side)), dim=1)
            output_weights = _ste_quantize(self.output_weights, -128, 127)
            output_bias = _ste_quantize(self.output_bias, -2147483648, 2147483647)
            weights = output_weights[buckets]
            # Keep the scale identical to nnue3.cpp; final integer division is
            # deliberately left continuous for useful gradients during training.
            return (pair * weights).sum(dim=1) * (SCALE / (QA * QB)) + output_bias

else:
    class SNN3Model:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("PyTorch is required for SNN3 training; install torch")


def _to_device(data, device):
    ids, mirror_ids, y, weights, turns, buckets = data
    return (
        torch.as_tensor(ids, dtype=torch.long, device=device),
        torch.as_tensor(mirror_ids, dtype=torch.long, device=device),
        torch.as_tensor(y, dtype=torch.float32, device=device),
        torch.as_tensor(weights, dtype=torch.float32, device=device),
        torch.as_tensor(turns, dtype=torch.bool, device=device),
        torch.as_tensor(buckets, dtype=torch.long, device=device),
    )


def train(train_data, valid_data, epochs, batch_size, seed, resume_checkpoint=None,
          replay_data=None, threads=0, device_name="auto", checkpoint_output=None,
          patience=5, min_delta=0.001, metrics_path=None, max_minutes=60):
    if torch is None:
        raise RuntimeError("PyTorch is required for SNN3 training; install torch")
    torch.manual_seed(seed)
    np.random.seed(seed)
    if threads > 0:
        torch.set_num_threads(threads)
    if device_name == "auto":
        device = torch.device("cuda" if torch.cuda.is_available() else
                              "mps" if hasattr(torch.backends, "mps") and torch.backends.mps.is_available()
                              else "cpu")
    else:
        device = torch.device(device_name)
    print(f"Training device: {device}; CPU threads={torch.get_num_threads()}", flush=True)
    ids, mirror_ids, y, sw, turns, buckets = _to_device(train_data, device)
    vi, vmi, vy, vs, vturns, vbuckets = _to_device(valid_data, device)
    replay = _to_device(replay_data, device) if replay_data is not None else None
    initial_bias = float(np.average(train_data[2], weights=train_data[3]))
    model = SNN3Model(initial_bias).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=3e-4, weight_decay=1e-6)
    if resume_checkpoint:
        checkpoint_path = Path(resume_checkpoint)
        if checkpoint_path.suffix.lower() == ".npz":
            with np.load(checkpoint_path, allow_pickle=False) as saved:
                model.feature_bias.data.copy_(torch.as_tensor(saved["feature_bias"], device=device))
                model.feature_weights.weight.data.copy_(torch.as_tensor(saved["feature_weights"], device=device))
                model.output_weights.data.copy_(torch.as_tensor(saved["output_weights"], device=device))
                model.output_bias.data.copy_(torch.as_tensor(float(saved["output_bias"]), device=device))
        elif checkpoint_path.suffix.lower() == ".nnue":
            import struct
            raw = checkpoint_path.read_bytes()
            header = struct.unpack_from("<IIIIIhhi", raw, 0)
            if header != (0x334E4E53, 1, INPUTS, ACC, HEADS, QA, QB, SCALE):
                raise ValueError("resume SNN3 binary header mismatch")
            offset = 28
            fb = np.frombuffer(raw, dtype="<i2", count=ACC, offset=offset).astype(np.float32); offset += ACC * 2
            fw = np.frombuffer(raw, dtype="<i2", count=FEATURES * ACC, offset=offset).reshape(FEATURES, ACC).astype(np.float32); offset += FEATURES * ACC * 2
            ow = np.frombuffer(raw, dtype="i1", count=HEADS * OUT, offset=offset).reshape(HEADS, OUT).astype(np.float32); offset += HEADS * OUT
            bias = struct.unpack_from("<i", raw, offset)[0]; offset += 4
            if offset != len(raw):
                raise ValueError("resume SNN3 binary has trailing or truncated data")
            model.feature_bias.data.copy_(torch.as_tensor(fb, device=device))
            model.feature_weights.weight.data.copy_(torch.as_tensor(fw, device=device))
            model.output_weights.data.copy_(torch.as_tensor(ow, device=device))
            model.output_bias.data.copy_(torch.as_tensor(float(bias), device=device))
        else:
            saved = torch.load(checkpoint_path, map_location=device, weights_only=False)
            model.load_state_dict(saved["model"] if "model" in saved else saved)
            if isinstance(saved, dict) and "optimizer" in saved:
                optimizer.load_state_dict(saved["optimizer"])
        print(f"Resumed SNN3 checkpoint: {checkpoint_path}", flush=True)

    training_started = time.monotonic()
    training_deadline = training_started + max_minutes * 60 if max_minutes > 0 else None
    best_state = None
    best_loss = float("inf")
    best_optimizer = None
    stale_epochs = 0
    history_path = Path(metrics_path) if metrics_path else None
    if history_path:
        history_path.parent.mkdir(parents=True, exist_ok=True)
        history_path.write_text("", encoding="utf-8")
    n = len(ids)
    for epoch in range(epochs):
        model.train()
        lr = 5e-5 + (3e-4 - 5e-5) * 0.5 * (1.0 + math.cos(math.pi * epoch / max(1, epochs - 1)))
        for group in optimizer.param_groups:
            group["lr"] = lr
        order = torch.randperm(n, device=device)
        losses = []
        for start in range(0, n, batch_size):
            chosen = order[start:start + batch_size]
            new_count = len(chosen)
            if replay is not None and len(replay[0]) and new_count >= 2:
                new_count = max(1, round(len(chosen) * 0.70))
                replay_count = len(chosen) - new_count
                rid = torch.randint(0, len(replay[0]), (replay_count,), device=device)
                batch_ids = torch.cat((ids[chosen[:new_count]], replay[0][rid]), dim=0)
                batch_mirror = torch.cat((mirror_ids[chosen[:new_count]], replay[1][rid]), dim=0)
                batch_y = torch.cat((y[chosen[:new_count]], replay[2][rid]), dim=0)
                batch_w = torch.cat((sw[chosen[:new_count]], replay[3][rid]), dim=0)
                batch_turns = torch.cat((turns[chosen[:new_count]], replay[4][rid]), dim=0)
                batch_buckets = torch.cat((buckets[chosen[:new_count]], replay[5][rid]), dim=0)
            else:
                batch_ids, batch_mirror = ids[chosen], mirror_ids[chosen]
                batch_y, batch_w = y[chosen], sw[chosen]
                batch_turns, batch_buckets = turns[chosen], buckets[chosen]
            batch_w = batch_w / batch_w.mean().clamp_min(1e-6)
            optimizer.zero_grad(set_to_none=True)
            amp_enabled = device.type in ("cuda", "mps")
            with torch.amp.autocast(device_type=device.type, enabled=amp_enabled):
                pred = model(batch_ids, batch_turns, batch_buckets)
                mirrored_pred = model(batch_mirror, batch_turns, batch_buckets)
                mse = ((pred - batch_y).square() * batch_w).mean()
                symmetry = (pred - mirrored_pred).square().mean()
                loss = mse + 0.02 * symmetry
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            losses.append(float(loss.detach().float().cpu()))
        model.eval()
        with torch.no_grad():
            val_pred = model(vi, vturns, vbuckets)
            val_loss = float((((val_pred - vy).square() * vs).mean()).cpu())
            val_mae = float((val_pred - vy).abs().mean().cpu())
        train_loss = float(np.mean(losses))
        improved = val_loss < best_loss - min_delta
        if improved:
            best_loss = val_loss
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_optimizer = optimizer.state_dict()
            stale_epochs = 0
        else:
            stale_epochs += 1
        record = {"epoch": epoch + 1, "max_epochs": epochs, "train_loss": train_loss,
                  "validation_mse": val_loss, "validation_mae": val_mae,
                  "best_validation_mse": best_loss, "improved": improved,
                  "stale_epochs": stale_epochs}
        print(json.dumps(record, separators=(",", ":")), flush=True)
        if history_path:
            with history_path.open("a", encoding="utf-8") as metrics:
                metrics.write(json.dumps(record, separators=(",", ":")) + "\n")
                metrics.flush()
                os.fsync(metrics.fileno())
        if checkpoint_output:
            checkpoint_path = Path(checkpoint_output)
            checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            torch.save({"model": model.state_dict(), "optimizer": optimizer.state_dict(),
                        "best_validation_mse": best_loss, "epoch": epoch + 1},
                       checkpoint_path)
        if stale_epochs >= patience:
            print(f"early stopping after {epoch + 1} epochs; patience={patience}", flush=True)
            break
        if training_deadline is not None and time.monotonic() >= training_deadline:
            print(f"training time budget reached after {epoch + 1} complete epochs; checkpoint saved for resume", flush=True)
            break
    if best_state is None:
        raise RuntimeError("No SNN3 checkpoint was produced")
    model.load_state_dict(best_state)
    if checkpoint_output:
        Path(checkpoint_output).parent.mkdir(parents=True, exist_ok=True)
        torch.save({"model": model.state_dict(), "optimizer": best_optimizer,
                    "best_validation_mse": best_loss}, checkpoint_output)
        print(f"Saved resumable PyTorch checkpoint: {checkpoint_output}", flush=True)
    return (model.feature_bias.detach().cpu().numpy(),
            model.feature_weights.weight.detach().cpu().numpy(),
            model.output_weights.detach().cpu().numpy(),
            float(model.output_bias.detach().cpu()))



def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dataset",required=True,help="JSONL containing result-labelled self-play positions")
    ap.add_argument("--resume-checkpoint",default=None,help="Previous .pt or .npz SNN3 checkpoint")
    ap.add_argument("--replay-dataset",default=None,help="Previous pure-self-play JSONL replay buffer (30% of batches)")
    ap.add_argument("--checkpoint-output",default="training/artifacts/shadowbot4-sbnnue3.pt")
    ap.add_argument("--output",default="training/artifacts/shadowbot4-sbnnue3-float.npz")
    ap.add_argument("--epochs",type=int,default=20); ap.add_argument("--batch-size",type=int,default=32)
    ap.add_argument("--seed",type=int,default=7); ap.add_argument("--threads",type=int,default=0)
    ap.add_argument("--device",default="auto",choices=("auto","cpu","cuda","mps"))
    ap.add_argument("--patience",type=int,default=5)
    ap.add_argument("--min-delta",type=float,default=0.001)
    ap.add_argument("--metrics",default="training/artifacts/sbnnue3-metrics.jsonl")
    ap.add_argument("--max-minutes",type=float,default=60.0,help="Stop cleanly after an epoch once this training-time budget is reached; checkpoint is resumable")
    a=ap.parse_args()
    if a.epochs<1 or a.batch_size<2 or a.patience<1 or a.min_delta<0 or a.max_minutes<=0: ap.error("invalid training options")
    tr,va=load_dataset(a.dataset)
    replay=load_dataset(a.replay_dataset)[0] if a.replay_dataset else None
    print(f"Loaded SNN3 rows: train={len(tr[0])}, validation={len(va[0])}, replay={len(replay[0]) if replay else 0}",flush=True)
    fb,fw,ow,bias=train(tr,va,a.epochs,a.batch_size,a.seed,a.resume_checkpoint,replay,a.threads,a.device,a.checkpoint_output,a.patience,a.min_delta,a.metrics,a.max_minutes)
    out=Path(a.output); out.parent.mkdir(parents=True,exist_ok=True)
    np.savez(out,feature_bias=fb,feature_weights=fw,output_weights=ow,output_bias=np.asarray(bias,np.float32))
    print(f"Saved exporter-compatible float checkpoint: {out}",flush=True)

if __name__=="__main__": main()
