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
attacks, complex endgames, and tactics. Stockfish and Reckless are required.
Lc0 is preferred when a compatible weights file is provided; Triumviratus 9.0
is used as the fallback if Lc0 cannot start or analyse. If both optional
teachers fail, the required teachers continue.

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
PGN corpus URL is still required. A compatible Lc0 weights URL is optional;
without it, Triumviratus is the fallback teacher. The workflow has a
330-minute job limit and commits the trained network to the selected branch
after successful validation and gauntlets.
