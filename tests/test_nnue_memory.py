#!/usr/bin/env python3
"""Regression test: published move-result W/D/L memory is included in NNUE rows."""
import json
import tempfile
import unittest
from pathlib import Path

from training.train_nnue import load_rows


class NNUEMemoryImportTests(unittest.TestCase):
    def test_move_results_are_added_as_post_move_training_positions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dataset = root / "teacher.jsonl"
            memory = root / "move-results.json"
            start = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"
            dataset_fen = start + " 0 1"
            rows = []
            for index in range(40):
                rows.append({
                    "fen": dataset_fen,
                    "consensus_cp": 0,
                    "result": 0,
                    "split": "validation" if index < 8 else "train",
                    "strata": [],
                })
            dataset.write_text(
                "".join(json.dumps(row) + "\n" for row in rows),
                encoding="utf-8",
            )
            memory.write_text(json.dumps({
                start: {
                    "e2e4": {"w": 24, "d": 1, "l": 7},
                    "d2d4": {"w": 15, "d": 2, "l": 3},
                    "c2c4": {"w": 9, "d": 1, "l": 2},
                }
            }), encoding="utf-8")

            train, valid = load_rows(dataset, 0.25, None, memory)
            self.assertGreater(len(train[0]), 32)
            self.assertGreater(len(valid[0]), 8)
            self.assertEqual(train[0].shape[1:], (2, 32))
            self.assertEqual(valid[0].shape[1:], (2, 32))


if __name__ == "__main__":
    unittest.main()
