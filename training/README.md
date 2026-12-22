# Shadowbot SBNNUE2 self-play and teacher training

The offline trainer exports the exact SBNNUE2 binary consumed by the C++
runtime. Teacher engines are used only for offline labels and match testing;
Shadowbot's C++ search and evaluation implementation remains original.

## Data generation

The overnight workflow first builds Shadowbot and generates reproducible
self-play games with randomized legal opening prefixes. Defaults are 32 games
at depth 8; both values can be changed in the workflow inputs. Those games are
combined with the supplied PGN corpus.

The teacher dataset deduplicates full FEN positions and splits by game to keep
validation positions separate. It retains tactical positions (checks, captures,
and checking moves) and stratifies closed/locked-pawn middlegames, dynamic king
attacks, complex endgames, and tactics. The three required coaches are Stockfish, Triumviratus 9.0, and Reckless.
Their default relative weights are 50:50:30, normalised to approximately
38.46% Stockfish, 38.46% Triumviratus, and 23.08% Reckless. Lc0 is not part
of this three-coach configuration.

Teacher consensus is blended with game WDL in probability space:
`p = lambda * p_wdl + (1-lambda) * sigmoid(consensus_cp / 400)`.
The default `lambda=0.25` is configurable. Tactical and strategically
important strata receive extra sample weight.

## Training and validation

The trainer uses a deterministic seed, a held-out game-level validation set,
and early stopping after five epochs without validation improvement. It
restores the best validation checkpoint rather than blindly exporting the
last epoch. The overnight workflow then checks the network with the C++
loader and runs Cute Chess gauntlets against Stockfish limited to 2200 and
2400 Elo. Match reports and network artifacts are uploaded for review.

## Run

Open **Actions → Overnight SBNNUE2 training → Run workflow**. A reachable HTTPS
PGN corpus URL is still required. The default three-coach blend is Stockfish 50, Triumviratus 50, and Reckless 30 (relative weights). The workflow has a
330-minute job limit and commits the trained network to the selected branch
after successful validation and gauntlets.


## Per-move cost analysis

Before building the training dataset, the offline workflow analyses every played
ply for both colours with Stockfish, Triumviratus, and Reckless. It records the
played SAN move, coach evaluation before and after the move, centipawn/pawn
cost, and a coach-recommended alternative in `training/data/move-costs.jsonl`.
Post-move positions are added to NNUE training, with extra weight for larger
evaluation swings. This runs only in the offline training container and is not
called by the live Lichess bot. The JSONL is uploaded as a workflow artifact.

Mistake labels are based on evaluation loss, not a guaranteed tactical-motif
classifier: 2.00+ pawns is a major tactical/positional mistake, 1.00+ is a
tactical or strategic mistake, and 0.50+ is an inaccuracy.
