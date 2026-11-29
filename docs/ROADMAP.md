# Shadowbot 2.0 Roadmap

## M0 — Reliable foundation
- [x] Establish an original project structure and C++20 build.
- [x] Add a minimal UCI protocol shell.
- [ ] Add board representation and FEN parsing.
- [ ] Implement attack detection and legal move generation.
- [ ] Add perft tests and known-position validation.

## M1 — Correct playable engine
- [ ] Implement make/unmake with complete state restoration.
- [ ] Implement check, checkmate, stalemate, repetition, and fifty-move handling.
- [ ] Implement baseline evaluation and a legal move selector.
- [ ] Add UCI options and robust command parsing.

## M2 — Strong classical search
- [ ] Iterative deepening and negamax alpha-beta.
- [ ] Quiescence search and transposition table.
- [ ] Principal-variation search and aspiration windows.
- [ ] Killer/history move ordering and carefully validated pruning.
- [ ] Time management and interruption-safe search.

## M3 — Original evaluation
- [ ] Build a documented handcrafted evaluation.
- [ ] Add position and tactical regression suites.
- [ ] Design a Shadowbot-specific neural evaluation format and inference path.
- [ ] Train on curated data and validate by match results.

## M4 — Strength and release engineering
- [ ] Run colour-swapped, paired matches at fixed time controls.
- [ ] Estimate Elo with confidence intervals and enough games.
- [ ] Add native and WebAssembly release builds.
- [ ] Publish reproducible benchmarks and known limitations.

## Acceptance rules
- No feature is complete without tests.
- Perft correctness is required before search-strength work.
- Search depth, node count, training loss, or a small match sample are not Elo measurements.
- External engines are opponents/teachers for measurement, not code to copy.
