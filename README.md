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

## Status
Shadowbot currently uses the pinned chess-library dependency for legal move generation and board operations, with original C++ evaluation and search code. The search now includes iterative deepening up to 64 plies, PVS, aspiration windows, basic check extensions, quiescence, a configurable 1–1024 MB transposition table (64 MB default), twofold search repetition detection, 50-move and insufficient-material draw handling, and clock-managed move budgeting. Evaluation remains material plus simple piece-square terms. This is an early development engine; no playing strength rating has been measured yet.

See the [persistent VPS hosting and GitHub Actions deployment guide](docs/VPS_DEPLOYMENT.md), the [original-engine roadmap toward 2500 Elo](docs/ROADMAP_2500.md), [general roadmap](docs/ROADMAP.md), and [Lichess bot setup](docs/LICHESS_BOT.md).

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
