# Shadowbot 4.0 — Open-Source C++20 64-bit UCI Chess Engine

Shadowbot 4.0 is an independently implemented C++20 chess engine with a UCI interface, iterative-deepening alpha-beta search, transposition tables, selective search, and an optional Shadowbot SNN3 neural evaluator. The repository also contains a Lichess bot controller (@OfficalShadowbot) and a browser/WebAssembly arena.

## SNN3 architecture

The SNN3 feature transformer uses 768 piece-square inputs across 32 king buckets (24,576 feature rows), producing a 1,536-value accumulator for each king perspective. Clipped pairwise products combine the two perspectives into a 1,536-value vector, consumed by eight phase/material output heads. Feature weights are int16 and output weights are int8. Finny-style caches reuse accumulator deltas. The x86 build runtime-dispatches AVX2 and SSE2; a NEON implementation exists in source, but the current CMake platform guard targets x86-64.

The network is optional. Without a valid SNN3 artifact, the engine uses handcrafted evaluation. Do not describe a network as trained until it has been produced by the verified self-play pipeline and passed the C++ loader test.

## Search and UCI

Search includes iterative deepening, alpha-beta/PVS, quiescence, transposition-table move ordering, capture ordering, killer/history heuristics, late-move reductions and selective pruning. The current UCI build advertises Threads=1: Lazy SMP and multi-threaded search are not implemented. Example build: cmake -S shadowbot4 -B build-sb4 -DCMAKE_BUILD_TYPE=Release && cmake --build build-sb4 --parallel. Run the executable with uci, isready, position startpos and go depth 12.

## Lichess and Railway

The Python controller operates the Lichess BOT account @OfficalShadowbot. Rated games always run at full strength; casual games can use !elo 100 through !elo 3000. Railway's root Dockerfile builds shadowbot4/ in Release mode and starts bot.py with the exact executable path /app/build-sb4/shadowbot4.

## Verification

Run cmake -S shadowbot4 -B build-sb4 -DCMAKE_BUILD_TYPE=Release, cmake --build build-sb4 --parallel, then ctest --test-dir build-sb4 --output-on-failure. Strength claims require reproducible paired matches and uncertainty reporting; a single game or node-count benchmark is not an Elo measurement.

---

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
- Evaluation: material, piece-square terms, pawn structure, king safety, mobility, and eventually a Shadowbot-trained neural evaluator.
- Protocol: UCI for compatibility with chess GUIs and tournament tools.
- Build targets: native C++ first; WebAssembly after the core is stable.
- Testing: perft, tactical suites, fixed-position tests, and statistically meaningful match testing.

## 16-upgrade development plan

Track the complete implementation sequence, acceptance gates and test requirements in the [Shadowbot 3.0 16-upgrade roadmap](docs/SHADOWBOT_16_UPGRADES.md). Existing functionality is audited before any duplicate implementation is added.

## Status
Shadowbot uses the pinned chess-library dependency for legal move generation and board operations, with original C++ evaluation and search code. Search includes iterative deepening, PVS, aspiration windows, check and selective recapture/passed-pawn extensions, quiescence with SEE and delta pruning, a configurable 1–1024 MB transposition table, repetition and draw handling, null-move pruning with verification, reverse futility pruning, history-aware LMR, deferred quiet-move recovery, and clock-managed move budgeting. Evaluation includes material and piece-square terms, pawn structure, king safety, bishop pair, rook files, mobility, and knight outposts. These are development heuristics, not a measured playing-strength claim.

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

Commit or otherwise provide the resulting `eval-weights.json` to the Actions runtime to load it into Shadowbot's original C++ evaluator through its `EvalWeightsFile` UCI option. The trainer also writes `teacher-training.json` for inspection. The current fitted terms are pawn structure, king safety, piece mobility, and knight outposts. Training normalizes feature scales and requires at least 100 analysed positions before publishing weights; training quality still depends on PGN diversity and teacher depth.


## FEN-to-WDL experience book

The live controller keeps the existing UCI engine, Lichess connections, tablebase flow,
and game loop. Its outcome book is a separate JSON store by default.

- A move needs at least 3 recorded games (configurable from 3 to 5).
- Moves below a 45% Laplace-smoothed win rate are rejected.
- UCB1-style exploration ranks only moves that pass both gates.
- W/D/L is recorded from the perspective of the player who made the move, regardless
  of whether Shadowbot was White or Black.
- Experience-book moves are checked against the existing C++ engine; moves with a
  large evaluation drop fall back to normal engine search and are not reinforced.
- JSON writes use a same-directory temporary file, flush/fsync, and atomic replacement.

Optional settings (JSON remains the default):

| Variable | Default | Purpose |
| --- | --- | --- |
| `SHADOWBOT_LEARNING_MIN_GAMES` | `3` | Evidence gate, clamped to 3–5 |
| `SHADOWBOT_LEARNING_MIN_WIN_RATE` | `0.45` | Minimum smoothed win rate |
| `SHADOWBOT_LEARNING_UCB_EXPLORATION` | `0.08` | UCB exploration weight |
| `SHADOWBOT_BOOK_VERIFY_DEPTH` | `4` | Engine depth for book-move verification |
| `SHADOWBOT_BOOK_MAX_EVAL_DROP_CP` | `250` | Maximum allowed evaluation drop |
| `SHADOWBOT_LEARNING_BACKEND` | `json` | Set to `sqlite` to use the optional SQLite store |
| `SHADOWBOT_LEARNING_SQLITE_PATH` | `/data/shadowbot-learning/move-results.sqlite3` | SQLite database path |

The live bot stores new game reinforcements only after engine-quality filtering in
`docs/memory/verified-move-results.json`. The existing W/D/L history was retained as the
initial seed rather than discarded; every seeded experience move must still pass the new
confidence, win-rate, legality, and engine-evaluation checks before it can be played.
The Pages-facing `docs/memory/move-results.json` is rebuilt from that source plus the
separately filtered idle self-play file, so scheduled exports do not reintroduce raw PGN
moves. Switching to SQLite is opt-in and local to the bot runtime; use a persistent data
volume for it, because the default GitHub Actions runner filesystem is temporary. JSON
remains the default and continues publishing to GitHub Pages.

## Opponent analysis from PGN

Analyse completed Shadowbot games against each opponent without changing live-game
behaviour:

```sh
python tools/analyze_opponents.py games/*.pgn --output opponent-report.json
```

The JSON report includes W/D/L and score percentage, recurring opening move
sequences (UCI), and the opponent's most frequent SAN moves by ply. Increase or
reduce the opening sample with `--opening-plies 6`. The report is descriptive:
it does not label moves as blunders or infer intent. PGN headers are used only
as opponent labels in the local report; no data is uploaded by this tool.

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
