# Shadowbot 3.0

Shadowbot is an original chess-engine project built from the ground up. The goal is to develop a highly competitive engine through sound chess engineering, careful testing, and original evaluation methods.

**Shadowbot does not copy Stockfish.** External engines may be used as opponents or training teachers where appropriate; Shadowbot's code, architecture, and evaluation remain independently designed.

## Principles
- Correctness before strength: legal move generation, make/unmake, and perft tests come first.
- Measurable progress: every search or evaluation change must pass regression tests and paired-game testing.
- Reproducibility: fixed positions, documented settings, and repeatable benchmarks.
- Original implementation: independently designed code and evaluation.

## Planned architecture
- Core: board representation, FEN, attacks, legal move generation, make/unmake.
- Search: iterative deepening, negamax alpha-beta, quiescence, transposition table, move ordering, and selective search.
- Evaluation: handcrafted terms plus an optional original Shadowbot-trained neural evaluator.
- Protocol: UCI for compatibility with chess GUIs and tournament tools.
- Build targets: native C++ first; WebAssembly after the core is stable.
- Testing: perft, tactical suites, fixed-position tests, and statistically meaningful match testing.

## Status
Shadowbot currently uses the pinned chess-library dependency for legal move generation and board operations, with original C++ evaluation and search code. The search now includes iterative deepening up to 64 plies, PVS, aspiration windows, basic check extensions, quiescence, a configurable 1–1024 MB transposition table (64 MB default), twofold search repetition detection, 50-move and insufficient-material draw handling, and clock-managed move budgeting. Evaluation combines material, positional terms, and an optional Shadowbot-specific 768-32-1 neural evaluator. The NNUE-style evaluator is disabled until a trained network is supplied; no playing strength rating has been measured yet.

See the [persistent VPS hosting and GitHub Actions deployment guide](docs/VPS_DEPLOYMENT.md), the [original-engine roadmap toward 2500 Elo](docs/ROADMAP_2500.md), [general roadmap](docs/ROADMAP.md), and [Lichess bot setup](docs/LICHESS_BOT.md).


## Merged opening book and offline teacher training

The GitHub Actions bot job builds a temporary merged Polyglot book from:
- Jeroen Noomen's Rebel book,
- Cerebellum Light 3Merge (200916),
- Sedat Canbaz's Perfect 2021 book.

The workflow keeps the downloaded source archives unchanged, merges their Polyglot entries with the Polyglot `merge-book` command, validates the final 16-byte-entry format, and caches the merged `book.bin`. Perfect 2021 is offered for non-commercial use; respect the author's distribution terms and do not sell or redistribute modified source packages.

The C++ search already contains TT-first move ordering, MVV-LVA/SEE capture ordering, two killer slots per ply, history and countermove heuristics, zugzwang-aware null-move pruning, and late-move reductions with full-depth re-search. Perft and tactical regression checks run in GitHub Actions.

Stockfish (or another UCI engine) can be used **offline only** to fit Shadowbot's own positional evaluation weights from PGN positions. The teacher does not participate in live games. Example:

```sh
python learning.py train-teacher \
  --pgn master-games.pgn \
  --teacher-engine /usr/games/stockfish \
  --depth 12 \
  --max-positions 1000 \
  --output eval-weights.json
```

Commit or otherwise provide the resulting `eval-weights.json` to the Actions runtime to load it into Shadowbot's original C++ evaluator through its `EvalWeightsFile` UCI option. The trainer also writes `teacher-training.json` for inspection. The current fitted terms are pawn structure, king safety, and piece mobility; training quality depends on the PGN sample and teacher depth.


## Original Shadowbot neural evaluation (NNUE-style)

Shadowbot now has its own small neural evaluator and offline teacher trainer. It is independently implemented and uses a separate \`SBNNUE1\` binary format; it cannot load Stockfish \`.nnue\` files. The first version uses 768 piece-square features, 32 clipped-ReLU hidden units, and one centipawn output. It blends with the existing handcrafted evaluation, preserving the old evaluator when no network is loaded.

Build the engine, then train from completed PGNs with an offline UCI teacher:

\`\`\`sh
python -m pip install -r requirements.txt
python tools/train_nnue.py \\
  --pgn teacher-games.pgn \\
  --teacher-engine /usr/games/stockfish \\
  --depth 10 \\
  --max-positions 5000 \\
  --epochs 80 \\
  --output shadowbot.nnue
\`\`\`

Load it through UCI (the teacher is not used during live games):

\`\`\`text
setoption name NNUEFile value shadowbot.nnue
setoption name NNUEWeight value 50
\`\`\`

\`NNUEWeight\` controls the blend from 0 (handcrafted only) to 100 (neural only). The default is 0 so the network stays inactive until explicitly enabled and validated. Training has to be run separately to produce the binary; the repository does not include untrained placeholder weights. The first version recomputes the sparse feature accumulator for each evaluation; incremental make/unmake accumulator caching and match-based strength validation remain future work. Do not enable it as the default live evaluator until paired-game testing shows a measurable improvement.

## Build
Requires CMake 3.20+ and a C++20 compiler.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```

## Polyglot opening book

Shadowbot supports standard Polyglot `.bin` opening books. During CMake configuration,
it downloads the compact `gm2001.bin` book from the public
[`donna_opening_books` collection](https://github.com/michaeldv/donna_opening_books)
if `book.bin` is not already present. The book is attributed to Oliver Deville
(GM games from 2001–2013, minimum 2530 Elo) and remains the work of its original author.
Choose another file with the UCI `BookFile` option or disable book moves with
`OwnBook=false`.

Clock management uses separate soft and hard deadlines and a configurable 250 ms
default move-overhead reserve (`Move Overhead` UCI option).
