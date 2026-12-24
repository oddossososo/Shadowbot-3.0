# Shadowbot 3.0 — 16-Upgrade Development Plan

This is the consolidated implementation tracker for the 16 requested upgrade areas. It is a plan, not a claim that every item is already implemented. Existing code must be audited and tested before adding replacements; preserve Shadowbot's original C++20 search and evaluation architecture. Stockfish, Lc0 and other engines may be opponents or training teachers, never source code to copy.

## 1. Finish and verify the native engine
- [ ] Audit legal move generation and make/unmake state restoration.
- [ ] Test castling, en passant, promotions, checks, mate, stalemate and draw rules.
- [ ] Run start-position, Kiwipete and edge-case perft suites against known counts.
- [ ] Fix every illegal move or restoration mismatch before strength tuning.

## 2. Improve the search core
- [ ] Audit the existing transposition table: keys, depth, bounds, replacement, generations and mate-score normalization.
- [ ] Verify TT/PV move ordering and hash-size handling.
- [ ] Add/validate SEE, history, killer and countermove ordering.
- [ ] Tune LMR and null-move pruning independently with tactical and zugzwang tests.

## 3. Build Shadowbot's own NNUE
- [ ] Preserve the original SBNNUE architecture and inference format.
- [ ] Train on curated, legally usable positions.
- [ ] Keep train/validation/test splits separate and report held-out metrics.
- [ ] Benchmark inference speed and playing strength before enabling it by default.

## 4. Multi-teacher training
- [ ] Support Stockfish, Lc0 and other available UCI teachers through configurable adapters.
- [ ] Normalize score perspectives and calibrate/blend teacher targets.
- [ ] Record teacher identity, version, settings and provenance with each dataset.
- [ ] Fall back cleanly when a teacher is unavailable; do not block the whole training run.

## 5. Validate NNUE before deployment
- [ ] Run format, load, finite-value and inference consistency tests.
- [ ] Compare candidate networks against the current champion using paired games.
- [ ] Promote only a statistically supported improvement; retain rollback artifacts.

## 6. Train through self-play
- [ ] Generate positions and game outcomes with reproducible seeds/settings.
- [ ] Learn from wins, draws and losses while filtering corrupted or low-quality games.
- [ ] Keep datasets versioned and avoid training/validation leakage.

## 7. Champion selection and rollback
- [ ] Maintain separate candidate and champion network files.
- [ ] Promote only after correctness, validation and match gates pass.
- [ ] Keep the last known-good engine/network and provide an easy rollback.

## 8. Serious engine tournaments
- [ ] Run fixed-time-control matches against several Stockfish strengths and other opponents.
- [ ] Use paired games with colours reversed and identical openings.
- [ ] Record hardware, compiler, hash, threads, time control and engine commits.
- [ ] Reject changes that lose strength or introduce reliability regressions.

## 9. ShadowTest
- [ ] Provide a repeatable arena for comparing engine versions and parameter sets.
- [ ] Support parallel games within CPU/RAM limits and isolate each engine process.
- [ ] Store PGNs, results, crashes, time forfeits and configuration metadata.
- [ ] Send useful losing positions and checkmates to an idea/analysis queue.

## 10. Opening-book learner
- [ ] Learn candidate moves from completed games and trusted opening data.
- [ ] Require a minimum sample size and use smoothed results, not raw win rate.
- [ ] Filter blunders, track colour and opponent strength, and keep book updates atomic.
- [ ] Benchmark book changes separately from search changes.

## 11. Opponent analyser
- [ ] Build per-opponent statistics from legal, completed games only.
- [ ] Identify broad tendencies such as opening choices and recurring tactical errors.
- [ ] Use the information only for safe move-ordering/opening preparation; never override legality or sound search.
- [ ] Respect platform rules and avoid collecting unnecessary personal data.

## 12. Adaptive time management
- [ ] Audit hard/soft deadlines, increment handling, overhead and stop responsiveness.
- [ ] Allocate more time to complex positions while preserving a strict clock-safety margin.
- [ ] Test bullet, blitz and rapid controls, including low-time and interrupted-search cases.
- [ ] Never allow analysis or external API calls to risk a flag.

## 13. Position understanding
- [ ] Improve and document original positional terms: pawn structure, king safety, mobility, outposts, rook files and bishop pair.
- [ ] Add tapered middlegame/endgame evaluation where justified.
- [ ] Use feature ablation and held-out tuning to detect regressions and overfitting.
- [ ] Keep evaluation deterministic and test score symmetry.

## 14. Automated Elo tracker
- [ ] Track rating estimates per commit and candidate configuration.
- [ ] Include game count, score, time control, opponent baseline and confidence intervals.
- [ ] Separate measured Elo from search depth, NPS and small-sample estimates.
- [ ] Publish machine-readable history and a simple progress report.

## 15. Syzygy endgame hardening
- [ ] Keep the existing Lichess Syzygy integration; do not build a duplicate tablebase service.
- [ ] Verify the 3–7-piece eligibility rules, castling/en-passant edge cases and 50-move handling.
- [ ] Test API timeouts, rate limits, malformed responses and unavailable-service fallback.
- [ ] Fall back to the native C++ engine safely and record probe/use statistics.

## 16. Multi-threading and performance
- [ ] Profile before optimizing; establish repeatable NPS and fixed-position benchmarks.
- [ ] Audit thread safety for board state, TT access, NNUE accumulators, stop flags and counters.
- [ ] Add or tune parallel search only when correctness and scaling tests justify it.
- [ ] Benchmark memory, CPU use and playing strength on Railway and GitHub Actions hardware.

## Delivery gates and order
1. Correctness and perft (1).
2. Search, timing and performance (2, 12, 16).
3. Evaluation and teacher/NNUE pipeline (3, 4, 5, 13).
4. Self-play, champion promotion and book learning (6, 7, 10).
5. ShadowTest, tournaments, Elo and opponent analysis (8, 9, 11, 14).
6. Syzygy hardening (15), retaining the existing Lichess integration.

## Non-negotiable acceptance rules
- No feature is marked complete without tests and evidence.
- No external engine code is copied into Shadowbot.
- No candidate replaces the current champion without passing validation and paired-match gates.
- GitHub Actions and Railway training/deployment workflows must remain independently usable.
- Do not claim a target Elo or guaranteed human-beating strength without statistically meaningful results.
