# Shadowbot 2.0: Roadmap to a 2500+ Elo Engine

This is a development target, not an Elo guarantee. Elo is only meaningful after reproducible games against engines with known ratings under controlled conditions.

## Current milestone: search v1

- C++20 UCI executable.
- Legal move generation and make/unmake are supplied by the pinned chess-library dependency.
- Material and simple piece-square evaluation.
- Capture quiescence.
- Iterative deepening with completed-iteration best-move retention.
- Principal-variation search (PVS) and aspiration windows.
- Basic check extensions, draw checks, and clock-based move budgeting.

Not yet implemented or verified: a standalone bitboard/magic core, perft suite, repetition history, transposition table, SEE, killer/history/countermove ordering, null-move pruning, LMR, full time/stop protocol, advanced evaluation, NNUE, or a measured rating.

## Phase 0 — correctness gate

1. Pin and document the chess-library dependency; keep all engine-specific search/evaluation code original.
2. Add unit tests for FEN parsing, UCI move parsing, promotions, castling, en passant, checkmate, stalemate, and draw rules.
3. Add perft tests for start position, Kiwipete, and targeted edge-case positions. Verify known node counts at several depths before optimizing.
4. Add CI that configures, builds, runs tests, and performs a UCI smoke test. A successful compile is not a strength result.
5. Add a fixed tactical/regression position suite and record nodes, score, best move, and elapsed time.

**Exit gate:** all tests pass repeatedly; no illegal moves; perft counts match reference counts.

## Phase 1 — search foundations

1. Iterative deepening and fail-soft negamax alpha-beta.
2. Correct repetition detection using the actual position-key history, plus 50-move and insufficient-material handling.
3. Quiescence with promotions, check evasions, capture ordering, and carefully validated delta pruning.
4. Transposition table with position keys, depth, bound type, best move, generation, and mate-distance score normalization.
5. TT/PV move ordering, MVV-LVA or SEE capture ordering, then killer and history heuristics.
6. PVS and aspiration windows; test against full-window alpha-beta for identical root scores.
7. Search instrumentation: nodes, NPS, TT hit rate, cutoffs, completed depth, and principal variation.

**Exit gate:** tactical suite improves without correctness regressions; repeatable self-play shows a statistically significant gain.

## Phase 2 — selective search

1. Static exchange evaluation (SEE), verified against tactical capture positions.
2. Null-move pruning with zugzwang safeguards and verification search where needed.
3. Late-move reductions (LMR), tuned from measured results rather than copied constants.
4. Reverse futility pruning, razoring, futility pruning, and late-move pruning, each introduced separately with regression tests.
5. Singular extensions only after the TT and bound semantics are proven correct.
6. Add a reliable asynchronous stop mechanism and hard time checks; implement UCI `stop`, `ponderhit`, and `go infinite` correctly.

**Exit gate:** no time forfeits in clock tests; pruning changes retain tactical reliability and improve match results.

## Phase 3 — evaluation

1. Tapered middlegame/endgame evaluation with a documented phase calculation.
2. Piece-square tables and material values with automated tuning.
3. Pawn hash table; passed, isolated, doubled, and backward pawn terms.
4. Bishop pair, mobility, rook files/seventh rank, outposts, king shelter, and king-zone danger.
5. Texel-style tuning on legally sourced, well-labelled positions; hold out validation data to detect overfitting.
6. Consider an original NNUE evaluator only after a stable classical baseline exists. Train or license training data appropriately and benchmark SIMD implementations on supported CPUs.

**Exit gate:** held-out evaluation quality and match strength improve, not merely training loss.

## Phase 4 — performance and protocol

1. Profile first. Optimize measured hot paths before replacing the board representation.
2. If profiling justifies it, build an independently tested bitboard core with attack tables, incremental occupancy, Zobrist hashing, and make/unmake.
3. Compare magic-bitboard and PEXT approaches on target hardware; do not assume one is universally faster.
4. Add configurable Hash size, Threads if supported, Clear Hash, UCI options, and robust parsing of position/go commands.
5. Implement time allocation from remaining clock and increment, with safety margins and hard deadlines.
6. Benchmark NPS and strength on identical hardware and compiler settings.

## Phase 5 — rating validation

- Use cutechess-cli or an equivalent tournament runner with fixed openings, time control, hardware, and engine settings.
- Play paired matches against known UCI engines and maintain a fixed opponent pool.
- Use enough games to report an Elo estimate with confidence intervals; avoid rating claims from a handful of games.
- Keep SPRT or another predeclared acceptance rule for changes.
- Track every accepted change and retain the previous best version.

A 2500+ rating depends on the rating pool, time control, hardware, and testing conditions. Treat 2500 as a long-term measured target, never as a feature checklist outcome.
