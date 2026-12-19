# Shadowbot SBNNUE2 three-teacher training

The offline trainer exports the exact SBNNUE2 binary consumed by `src/nnue.cpp`:
10 king buckets × 768 features, a 256-wide incremental accumulator, a 512→32
hidden layer, and one centipawn output. Feature indexing mirrors the C++ runtime:
side-to-move perspective first, horizontal king-side mirroring, and the same
10-bucket rank/file mapping.

## Dataset and labels

`build_teacher_dataset.py` requires Stockfish, Lc0 and Reckless UCI engines.
It filters out positions in check and moves that are captures or give check,
then stratifies closed/locked-pawn middlegames, dynamic king attacks and
8–20-piece complex endgames. Positions with absolute teacher consensus above
900 cp are excluded. Game-level splits keep validation positions separate.

The target blends the three-teacher consensus probability with the game WDL:
`p = lambda * p_wdl + (1-lambda) * sigmoid(consensus_cp / 400)`; the blended
probability is converted back to centipawns before training. The default
`lambda=0.25` is configurable.

## Manual overnight run

Use **Actions → Overnight SBNNUE2 training → Run workflow**. Supply a PGN URL
and a compatible Lc0 network URL. The workflow has a 330-minute job guard,
builds the offline teacher image, trains, checks the exported network with the
C++ loader, runs Cute Chess matches against Stockfish limited to 2200 and 2400
Elo, uploads logs and weights, and commits the network artifact to the selected
branch. Teacher engines are used only for offline labels and match testing;
Shadowbot's C++ search and evaluation implementation remains original.
