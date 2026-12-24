#!/usr/bin/env python3
"""Runtime and provenance regression tests for the SBNNUE3 trainer."""
from __future__ import annotations

import importlib.util
import json
import tempfile
from pathlib import Path

import torch

MODULE_PATH = Path(__file__).with_name("train_nnue3.py")
spec = importlib.util.spec_from_file_location("shadowbot4_train_nnue3", MODULE_PATH)
trainer = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(trainer)


def main() -> None:
    torch.set_num_threads(1)
    assert trainer.PERSPECTIVE_OUTPUTS == 768

    model = trainer.SNN3Model()
    ids = torch.full((2, 2, 64), -1, dtype=torch.long)
    ids[0, 0, 0] = 1
    ids[0, 1, 0] = 2
    ids[1, 0, 0] = 3
    ids[1, 1, 0] = 4
    turns = torch.tensor([True, False], dtype=torch.bool)
    buckets = torch.tensor([0, 7], dtype=torch.long)
    prediction = model(ids, turns, buckets)
    assert prediction.shape == (2,)
    assert torch.isfinite(prediction).all().item()

    with tempfile.TemporaryDirectory() as temp:
        dataset = Path(temp) / "invalid.jsonl"
        dataset.write_text(json.dumps({
            "source": "external-engine",
            "game_id": "must-be-rejected",
            "fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
            "result": 1,
        }) + "\n", encoding="utf-8")
        try:
            trainer.load_dataset(str(dataset))
        except ValueError as exc:
            assert "source must be exactly shadowbot4-selfplay" in str(exc)
        else:
            raise AssertionError("external-engine training row was accepted")

    generator = Path(__file__).with_name("generate_selfplay.py").read_text(encoding="utf-8")
    assert "--sparring-engine" not in generator
    assert "sparring_engine" not in generator
    assert 'SOURCE = "shadowbot4-selfplay"' in generator

    print("SBNNUE3 forward-pass and strict self-play provenance tests passed")


if __name__ == "__main__":
    main()
