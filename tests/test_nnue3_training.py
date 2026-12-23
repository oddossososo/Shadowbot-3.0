import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import chess

from shadowbot4.train_nnue3 import load_dataset


class SBNNUE3TrainingTests(unittest.TestCase):
    def test_move_memory_rows_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = Path(directory) / "move-memory.jsonl"
            row = {
                "source": "shadowbot4-move-memory",
                "game_id": "memory-game",
                "fen": chess.STARTING_FEN,
                "result": 0,
                "split": "train",
            }
            dataset.write_text(json.dumps(row) + "\\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "source must be exactly"):
                load_dataset(str(dataset))

    def test_teacher_labels_are_not_misclassified_as_selfplay(self):
        with tempfile.TemporaryDirectory() as directory:
            dataset = Path(directory) / "selfplay.jsonl"
            row = {
                "source": "shadowbot4-selfplay",
                "game_id": "bad-row",
                "fen": chess.STARTING_FEN,
                "result": 0,
                "split": "train",
                "teacher_cp": 25,
            }
            dataset.write_text(json.dumps(row) + "\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "teacher-labelled"):
                load_dataset(str(dataset))


if __name__ == "__main__":
    unittest.main()
