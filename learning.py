"""Outcome-based move learning, mirrored to GitHub Pages.

Set SHADOWBOT_GITHUB_TOKEN in Railway to a token with Contents: Read and write.
The public Pages copy is refreshed whenever a completed game is recorded.
"""
import base64
import json
import logging
import os
import tempfile
import threading
import time
from pathlib import Path

import requests

LOG = logging.getLogger("shadowbot.learning")
DATA_DIR = Path(os.environ.get("SHADOWBOT_LEARNING_DIR", "/data/shadowbot-learning"))
DATA_FILE = DATA_DIR / "move-results.json"
_LOCK = threading.Lock()
_MIN_GAMES = max(2, int(os.environ.get("SHADOWBOT_LEARNING_MIN_GAMES", "3")))
REPO = os.environ.get("SHADOWBOT_MEMORY_REPO", "oddossososo/Shadowbot-3.0")
REPO_PATH = os.environ.get("SHADOWBOT_MEMORY_PATH", "docs/memory/move-results.json")
GITHUB_TOKEN = os.environ.get("SHADOWBOT_GITHUB_TOKEN", os.environ.get("GITHUB_TOKEN", "")).strip()
SELFPLAY_REPO_PATH = os.environ.get("SHADOWBOT_SELFPLAY_MEMORY_PATH", "docs/memory/selfplay-results.json")
SELFPLAY_PAGES_URL = os.environ.get("SHADOWBOT_SELFPLAY_PAGES_URL", "https://oddossososo.github.io/Shadowbot-3.0/memory/selfplay-results.json")
PAGES_URL = os.environ.get(
    "SHADOWBOT_PAGES_MEMORY_URL",
    "https://oddossososo.github.io/Shadowbot-3.0/memory/move-results.json",
)
_HTTP = requests.Session()
_REMOTE_LOADED = False


def _empty():
    return {}


def _read_pages():
    try:
        response = _HTTP.get(PAGES_URL, params={"v": str(int(time.time()))}, timeout=(5, 15))
        response.raise_for_status()
        value = response.json()
        return value if isinstance(value, dict) else None
    except (requests.RequestException, ValueError):
        LOG.warning("Could not load published Pages learning memory", exc_info=True)
        return None


def _load():
    global _REMOTE_LOADED
    try:
        with DATA_FILE.open("r", encoding="utf-8") as f:
            local = json.load(f)
        local = local if isinstance(local, dict) else _empty()
    except FileNotFoundError:
        local = _empty()
    except (OSError, ValueError):
        LOG.exception("Could not read local learning data")
        local = _empty()

    if not _REMOTE_LOADED:
        remote = _read_pages()
        _REMOTE_LOADED = True
        if remote is not None:
            # Pages is the shared source of truth across restarts/instances.
            local = remote
            _write_local(local)
            LOG.info("Loaded shared learning memory from GitHub Pages (%d positions)", len(local))
    return local


def _write_local(data):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="learning-", suffix=".tmp", dir=str(DATA_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, separators=(",", ":"), sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_name, DATA_FILE)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def _publish(data):
    if not GITHUB_TOKEN:
        LOG.warning("Learning saved locally but not published: set SHADOWBOT_GITHUB_TOKEN in Railway")
        return False
    url = f"https://api.github.com/repos/{REPO}/contents/{REPO_PATH}"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    payload = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
    for attempt in range(3):
        try:
            current = _HTTP.get(url, headers=headers, timeout=(5, 20))
            if current.status_code not in (200, 404):
                current.raise_for_status()
            body = {
                "message": "Update Shadowbot learned move memory",
                "content": base64.b64encode(payload).decode("ascii"),
                "branch": "main",
            }
            if current.status_code == 200:
                body["sha"] = current.json()["sha"]
            saved = _HTTP.put(url, headers=headers, json=body, timeout=(5, 30))
            if saved.status_code in (409, 422) and attempt < 2:
                time.sleep(1 + attempt)
                continue
            saved.raise_for_status()
            LOG.info("Published learning memory to GitHub; Pages will refresh on the next deployment")
            return True
        except (requests.RequestException, ValueError, KeyError):
            LOG.exception("Could not publish learning memory to GitHub")
            return False
    return False


def suggest_move(board):
    """Return a proven legal move, used only among available opening-book moves.

    This learned preference never overrides Stockfish during normal play.
    """
    key = _position_key(board.fen())
    with _LOCK:
        data = _load()
    entries = data.get(key, {})
    candidates = []
    for uci, stats in entries.items():
        games = int(stats.get("w", 0)) + int(stats.get("d", 0)) + int(stats.get("l", 0))
        if games < _MIN_GAMES:
            continue
        # Bayesian smoothing gives unseen/rare moves a neutral prior.
        # This prevents three lucky games from dominating a larger evidence base.
        wins = int(stats.get("w", 0))
        draws = int(stats.get("d", 0))
        score = (wins + 0.5 * draws + 2.0) / (games + 4.0)
        candidates.append((score, games, uci))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    best_score, _, best_uci = candidates[0]
    if best_score < 0.55:
        return None
    try:
        import chess
        move = chess.Move.from_uci(best_uci)
        return move if move in board.legal_moves else None
    except (ValueError, TypeError):
        return None


def _position_key(fen):
    return " ".join(fen.split()[:4])


def record_selfplay_game(positions, result):
    """Persist self-play outcomes separately so scheduled sync can merge them."""
    if result not in ("win", "draw", "loss") or not positions:
        return
    field = {"win": "w", "draw": "d", "loss": "l"}[result]
    local_path = DATA_DIR / "selfplay-results.json"
    url = f"https://api.github.com/repos/{REPO}/contents/{SELFPLAY_REPO_PATH}"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    with _LOCK:
        for attempt in range(3):
            sha = None
            data = None
            if GITHUB_TOKEN:
                try:
                    current = _HTTP.get(url, headers=headers, timeout=(5, 20))
                    if current.status_code == 200:
                        remote_file = current.json()
                        sha = remote_file.get("sha")
                        encoded = remote_file.get("content", "")
                        data = json.loads(base64.b64decode(encoded).decode("utf-8"))
                    elif current.status_code != 404:
                        current.raise_for_status()
                except (requests.RequestException, ValueError, KeyError, TypeError):
                    LOG.exception("Could not read current self-play memory from GitHub")
                    return
            if not isinstance(data, dict):
                try:
                    if local_path.is_file():
                        data = json.loads(local_path.read_text(encoding="utf-8"))
                    else:
                        response = _HTTP.get(
                            SELFPLAY_PAGES_URL,
                            params={"v": str(int(time.time()))},
                            timeout=(5, 15),
                        )
                        response.raise_for_status()
                        data = response.json()
                except (OSError, requests.RequestException, ValueError):
                    data = {}
            if not isinstance(data, dict):
                data = {}

            for fen, uci in positions:
                key = _position_key(fen)
                moves = data.setdefault(key, {})
                stats = moves.setdefault(uci, {"w": 0, "d": 0, "l": 0})
                stats[field] = int(stats.get(field, 0)) + 1

            DATA_DIR.mkdir(parents=True, exist_ok=True)
            local_path.write_text(
                json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n",
                encoding="utf-8",
            )
            if not GITHUB_TOKEN:
                LOG.warning("Self-play results saved locally but not published: GitHub Actions write token unavailable")
                return

            payload = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
            body = {
                "message": "Update Shadowbot self-play learning memory",
                "content": base64.b64encode(payload).decode("ascii"),
                "branch": "main",
            }
            if sha:
                body["sha"] = sha
            try:
                saved = _HTTP.put(url, headers=headers, json=body, timeout=(5, 30))
                if saved.status_code in (409, 422) and attempt < 2:
                    time.sleep(1 + attempt)
                    continue
                saved.raise_for_status()
                LOG.info("Published self-play learning memory (%d positions)", len(data))
                return
            except (requests.RequestException, ValueError, KeyError):
                LOG.exception("Could not publish self-play learning memory")
                return


def record_game(positions, result):
    """Add one finished game's move choices and publish the shared memory."""
    if result not in ("win", "draw", "loss") or not positions:
        return
    field = {"win": "w", "draw": "d", "loss": "l"}[result]
    with _LOCK:
        data = _load()
        for fen, uci in positions:
            key = _position_key(fen)
            moves = data.setdefault(key, {})
            stats = moves.setdefault(uci, {"w": 0, "d": 0, "l": 0})
            stats[field] = int(stats.get(field, 0)) + 1
        _write_local(data)
        _publish(data)
    LOG.info("Learning updated: result=%s bot_moves=%d positions=%d",
             result, len(positions), len(data))


# Offline teacher training -------------------------------------------------
# This code is invoked manually during development. The live Lichess bot
# never starts or consults a teacher engine; it only loads the resulting
# small numeric weights file into Shadowbot's own C++ evaluator.

def _teacher_features(board):
    import chess

    values = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 335,
              chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}
    base = 0
    pawn_files = [[0] * 8 for _ in range(2)]
    bishops = [0, 0]
    non_pawn_material = 0
    king_squares = [-1, -1]
    mobility = [0, 0]
    knight_outpost = 0

    for square, piece in board.piece_map().items():
        side = 0 if piece.color else 1
        sign = 1 if side == 0 else -1
        file_index, rank = chess.square_file(square), chess.square_rank(square)
        relative_rank = rank if side == 0 else 7 - rank
        center = 6 - abs(3 - file_index) - abs(3 - rank)
        value = values[piece.piece_type]
        if piece.piece_type == chess.PAWN:
            pawn_files[side][file_index] += 1
            value += relative_rank * 7
            if 2 <= file_index <= 5:
                value += 5
        elif piece.piece_type == chess.KNIGHT:
            value += center * 5
            non_pawn_material += values[piece.piece_type]
        elif piece.piece_type == chess.BISHOP:
            value += center * 3
            bishops[side] += 1
            non_pawn_material += values[piece.piece_type]
        elif piece.piece_type == chess.ROOK:
            non_pawn_material += values[piece.piece_type]
            if relative_rank == 6:
                value += 18
        elif piece.piece_type == chess.QUEEN:
            non_pawn_material += values[piece.piece_type]
            value += center
        else:
            king_squares[side] = square
        base += sign * value

        if piece.piece_type == chess.KNIGHT and 3 <= relative_rank <= 5:
            own_pawns = board.pieces(chess.PAWN, piece.color)
            enemy_pawns = board.pieces(chess.PAWN, not piece.color)
            supported = bool(board.attackers(piece.color, square) & own_pawns)
            challenged = bool(board.attackers(not piece.color, square) & enemy_pawns)
            if supported and not challenged:
                knight_outpost += sign * 18

        if piece.piece_type in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
            mobility[side] += len(board.attacks(square) - board.occupied_co[piece.color])

    pawn_structure = 0
    for side in range(2):
        sign = 1 if side == 0 else -1
        for file_index in range(8):
            if pawn_files[side][file_index] > 1:
                pawn_structure -= sign * 12 * (pawn_files[side][file_index] - 1)
        for square, piece in board.piece_map().items():
            if piece.piece_type != chess.PAWN or (0 if piece.color else 1) != side:
                continue
            file_index, rank = chess.square_file(square), chess.square_rank(square)
            relative_rank = rank if side == 0 else 7 - rank
            left = file_index > 0 and pawn_files[side][file_index - 1] > 0
            right = file_index < 7 and pawn_files[side][file_index + 1] > 0
            if not left and not right:
                pawn_structure -= sign * 10
            passed = True
            for enemy_file in range(max(0, file_index - 1), min(7, file_index + 1) + 1):
                for enemy_rank in range(8):
                    enemy = board.piece_at(chess.square(enemy_file, enemy_rank))
                    if enemy and enemy.piece_type == chess.PAWN and enemy.color != piece.color:
                        enemy_relative_rank = enemy_rank if side == 0 else 7 - enemy_rank
                        if enemy_relative_rank > relative_rank:
                            passed = False
                            break
                if not passed:
                    break
            if passed:
                pawn_structure += sign * (12 + relative_rank * relative_rank * 3)

    # Keep these non-pawn positional terms fixed in the C++ baseline.
    for side in range(2):
        sign = 1 if side == 0 else -1
        if bishops[side] >= 2:
            base += sign * 28
        for square, piece in board.piece_map().items():
            if piece.piece_type != chess.ROOK or (0 if piece.color else 1) != side:
                continue
            file_index = chess.square_file(square)
            friendly = enemy = False
            for rank in range(8):
                pawn = board.piece_at(chess.square(file_index, rank))
                if pawn and pawn.piece_type == chess.PAWN:
                    if (0 if pawn.color else 1) == side:
                        friendly = True
                    else:
                        enemy = True
            if not friendly and not enemy:
                base += sign * 18
            elif not friendly:
                base += sign * 10

    king_safety = 0
    endgame = non_pawn_material <= 2600
    for side, square in enumerate(king_squares):
        if square < 0:
            continue
        sign = 1 if side == 0 else -1
        file_index, rank = chess.square_file(square), chess.square_rank(square)
        center = 6 - abs(3 - file_index) - abs(3 - rank)
        if endgame:
            king_safety += sign * center * 8
        else:
            home_rank = 0 if side == 0 else 7
            king_safety -= sign * abs(rank - home_rank) * 9
            shield_rank = rank + 1 if side == 0 else rank - 1
            if 0 <= shield_rank < 8:
                for shield_file in range(max(0, file_index - 1), min(7, file_index + 1) + 1):
                    shield = board.piece_at(chess.square(shield_file, shield_rank))
                    if shield and shield.piece_type == chess.PAWN and (0 if shield.color else 1) == side:
                        king_safety += sign * 8

    return {
        "base": base,
        "pawn_structure": pawn_structure,
        "king_safety": king_safety,
        "mobility": mobility[0] - mobility[1],
        "knight_outpost": knight_outpost,
    }


def _solve_linear_system(matrix, vector):
    # Gaussian elimination with partial pivoting; no NumPy dependency needed.
    size = len(vector)
    a = [list(row) + [vector[i]] for i, row in enumerate(matrix)]
    for col in range(size):
        pivot = max(range(col, size), key=lambda row: abs(a[row][col]))
        if abs(a[pivot][col]) < 1e-9:
            raise ValueError("Not enough varied teacher positions to fit evaluation weights")
        a[col], a[pivot] = a[pivot], a[col]
        divisor = a[col][col]
        for j in range(col, size + 1):
            a[col][j] /= divisor
        for row in range(size):
            if row == col:
                continue
            factor = a[row][col]
            for j in range(col, size + 1):
                a[row][j] -= factor * a[col][j]
    return [a[i][size] for i in range(size)]


def train_teacher_weights(pgn_path, teacher_engine, depth=12, max_positions=1000,
                          output_path="eval-weights.json", data_path="teacher-training.json"):
    """Fit Shadowbot's tunable positional terms to offline UCI teacher scores."""
    import chess
    import chess.engine
    import chess.pgn

    examples = []
    engine = chess.engine.SimpleEngine.popen_uci(teacher_engine, timeout=60)
    try:
        with open(pgn_path, "r", encoding="utf-8", errors="replace") as pgn:
            while len(examples) < max_positions:
                game = chess.pgn.read_game(pgn)
                if game is None:
                    break
                board = game.board()
                for move in game.mainline_moves():
                    if len(examples) >= max_positions:
                        break
                    if board.is_valid() and not board.is_game_over():
                        info = engine.analyse(board, chess.engine.Limit(depth=depth))
                        score = info["score"].pov(chess.WHITE).score(mate_score=10000)
                        if score is not None:
                            features = _teacher_features(board)
                            examples.append({
                                "fen": board.fen(),
                                "teacher_cp_white": int(score),
                                **features,
                            })
                    board.push(move)
    finally:
        engine.quit()

    # A four-parameter fit on a tiny game sample is unstable. Refuse to
    # publish weights until there is enough varied evidence to constrain it.
    if len(examples) < 100:
        raise ValueError(f"Need at least 100 analysed positions; got {len(examples)}")

    # Scale each feature to unit RMS before ridge fitting. This makes the
    # regularizer comparable across centipawn-sized and mobility-count terms.
    prior = [1.0, 1.0, 0.0, 1.0]
    dimensions = len(prior)
    feature_rows = [
        [float(item["pawn_structure"]), float(item["king_safety"]),
         float(item["mobility"]), float(item["knight_outpost"])]
        for item in examples
    ]
    scales = [
        max(1.0, (sum(row[i] * row[i] for row in feature_rows) /
                  len(feature_rows)) ** 0.5)
        for i in range(dimensions)
    ]
    ridge = 25.0
    matrix = [[0.0] * dimensions for _ in range(dimensions)]
    vector = [0.0] * dimensions
    for item, raw_x in zip(examples, feature_rows):
        x = [raw_x[i] / scales[i] for i in range(dimensions)]
        target = float(item["teacher_cp_white"] - item["base"])
        for i in range(dimensions):
            vector[i] += x[i] * target
            for j in range(dimensions):
                matrix[i][j] += x[i] * x[j]
    for i in range(dimensions):
        matrix[i][i] += ridge
        vector[i] += ridge * prior[i] * scales[i]
    fitted_scaled = _solve_linear_system(matrix, vector)
    fitted = [fitted_scaled[i] / scales[i] for i in range(dimensions)]
    weights = {
        "pawn_structure": max(500, min(1500, round(fitted[0] * 1000))),
        "king_safety": max(500, min(1500, round(fitted[1] * 1000))),
        "mobility": max(-5, min(5, round(fitted[2]))),
        "knight_outpost": max(500, min(1500, round(fitted[3] * 1000))),
        "teacher": Path(teacher_engine).name,
        "positions": len(examples),
        "depth": depth,
        "format": 1,
    }
    Path(output_path).write_text(json.dumps(weights, indent=2) + "\n", encoding="utf-8")
    Path(data_path).write_text(json.dumps(examples, separators=(",", ":")) + "\n",
                                encoding="utf-8")
    LOG.info("Offline teacher fitted %d positions; weights=%s", len(examples), weights)
    return weights


def _training_cli():
    import argparse
    parser = argparse.ArgumentParser(description="Offline teacher training for Shadowbot evaluation")
    sub = parser.add_subparsers(dest="command", required=True)
    train = sub.add_parser("train-teacher", help="fit positional weights from a PGN using a UCI teacher")
    train.add_argument("--pgn", required=True)
    train.add_argument("--teacher-engine", required=True)
    train.add_argument("--depth", type=int, default=12)
    train.add_argument("--max-positions", type=int, default=1000)
    train.add_argument("--output", default="eval-weights.json")
    train.add_argument("--data-output", default="teacher-training.json")
    args = parser.parse_args()
    if args.command == "train-teacher":
        weights = train_teacher_weights(args.pgn, args.teacher_engine, args.depth,
                                        args.max_positions, args.output, args.data_output)
        print(json.dumps(weights, indent=2))


if __name__ == "__main__":
    _training_cli()
