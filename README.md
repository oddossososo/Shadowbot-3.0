# Marlin 2.0

Marlin is an original chess-engine project built from the ground up. The goal is to develop a highly competitive engine through sound chess engineering, careful testing, and original evaluation methods.

**Marlin does not copy Stockfish.** External engines may be used as opponents or training teachers where appropriate; Marlin's code, architecture, and evaluation remain independently designed.

## Principles
- Correctness before strength: legal move generation, make/unmake, and perft tests come first.
- Measurable progress: every search or evaluation change must pass regression tests and paired-game testing.
- Reproducibility: fixed positions, documented settings, and repeatable benchmarks.
- Original implementation: independently designed code and evaluation.

## Planned architecture
- Core: board representation, FEN, attacks, legal move generation, make/unmake.
- Search: iterative deepening, negamax alpha-beta, quiescence, transposition table, move ordering, and selective search.
- Evaluation: material, piece-square terms, pawn structure, king safety, mobility, and eventually a Marlin-trained neural evaluator.
- Protocol: UCI for compatibility with chess GUIs and tournament tools.
- Build targets: native C++ first; WebAssembly after the core is stable.
- Testing: perft, tactical suites, fixed-position tests, and statistically meaningful match testing.

## Status
This repository starts as a clean foundation. The first milestone is a correct, testable chess core—not an inflated depth or Elo claim.

See [the roadmap](docs/ROADMAP.md) and [Lichess bot setup](docs/LICHESS_BOT.md).

## Build
Requires CMake 3.20+ and a C++20 compiler.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
```
