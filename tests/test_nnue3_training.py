import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import chess

from shadowbot4.train_nnue3 import load_dataset


class SBNNUE3TrainingTests(unittest.TestCase):
    def test_published_move_results_are_imported_as_post_move_positions(self):
        start_fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
        memory_fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "selfplay.jsonl"
            memory = root / "move-results.json"
            rows = [
                {
                    "source": "shadowbot4-selfplay",
                    "game_id": f"game-{index}",
                    "fen": start_fen,
                    "result": 0,
                    "split": "validation" if index < 8 else "train",
                }
                for index in range(40)
            ]
            dataset.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            memory.write_text(json.dumps({
                memory_fen: {
                    "e2e4": {"w": 24, "d": 1, "l": 7},
                    "d2d4": {"w": 15, "d": 2, "l": 3},
                }
            }), encoding="utf-8")

            train, valid = load_dataset(str(dataset), str(memory))
            self.assertEqual(len(train[0]) + len(valid[0]), 42)
            targets = np.concatenate((train[1], valid[1]))
            weights = np.concatenate((train[2], valid[2]))
            self.assertTrue(np.any(np.abs(targets) > 1.0))
            self.assertTrue(np.any(weights > 1.0))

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
