# Shadowbot 4.0 — Open-Source C++20 64-bit UCI Chess Engine

Shadowbot 4.0 is an independently implemented C++20 chess engine with a UCI interface, iterative-deepening alpha-beta search, transposition tables, selective search, and an optional Shadowbot SNN3 neural evaluator. The repository also contains a Lichess bot controller (@OfficalShadowbot) and a browser/WebAssembly arena.

## SNN3 neural architecture

The SNN3 feature transformer uses 768 piece-square inputs across 32 king buckets (24,576 feature rows), producing a 1,536-value accumulator for each king perspective. Each perspective is clipped and transformed through pairwise products (SCReLU-style), yielding 768 values. The two perspective vectors are concatenated into a 1,536-value output vector consumed by eight material/phase output heads. Feature weights are int16 and output weights are int8.

- Finny-style accumulator caches reuse feature deltas between positions.
- The x86 build runtime-dispatches AVX2 and SSE2 paths.
- A NEON implementation exists in the evaluator source, but the current CMake platform guard targets x86-64.
- The network is optional. Without a valid SNN3 artifact, the engine uses its handcrafted evaluation.
- When training/artifacts/shadowbot4-sbnnue3.nnue exists at CMake configure time, GNU/Clang builds include its bytes in the executable and default EvalFile to &lt;embedded&gt;.

## Search and UCI

Search includes iterative deepening, alpha-beta/PVS, quiescence, transposition-table move ordering, capture ordering, killer/history heuristics, late-move reductions and selective pruning. The current UCI build advertises Threads=1; Lazy SMP and multi-threaded search are not implemented.

Build a Release engine:

    cmake -S shadowbot4 -B build-sb4 -DCMAKE_BUILD_TYPE=Release
    cmake --build build-sb4 --parallel
    ctest --test-dir build-sb4 --output-on-failure

Example UCI session:

    uci
    isready
    position startpos
    go depth 12
    quit

Useful diagnostics include bench, perft 5, and setoption name EvalFile value path/to/network.nnue. The test suite includes start-position perft depth 5, Kiwipete perft depth 4, mate-safety, SNN3 incremental evaluation, and SIMD parity.

## Self-play training

The SNN3 dataset accepts only rows whose source is exactly shadowbot4-selfplay. Shadowbot's own search centipawn score is blended with the actual game result. The optional sparring-engine mode uses another engine for moves only; it never uses the sparring engine's evaluation as a training label. Mistake positions are re-searched by Shadowbot and oversampled.

The PyTorch trainer supports automatic CUDA, Apple MPS, and multi-core CPU selection; horizontal mirror-consistency regularization; cosine learning-rate decay; checkpoint resume; and a 70/30 new/replay batch mix when a replay dataset is supplied. The overnight workflow exports SNN3, checks the C++ loader, runs paired Cute Chess validation against the current best, and promotes a candidate only when the match gate passes.

## Lichess bot and Railway

The Python controller connects to Lichess using a BOT token stored in the LICHESS_TOKEN environment variable. Rated games always run at full engine strength; rated !elo strength changes are rejected. Casual games support !elo 100 through !elo 3000. Bot profile: https://lichess.org/@/OfficalShadowbot.

The root Dockerfile builds shadowbot4/ in Release mode and starts bot.py with SHADOWBOT_ENGINE_PATH=/app/build-sb4/shadowbot4. A valid LICHESS_TOKEN must be configured in the deployment environment.

## Strength claims and development

No Elo claim is made from a single game, a node-count benchmark, or training loss. Strength changes require reproducible paired matches with the same binary, time control, openings, and alternating colours, plus uncertainty reporting.

See the workflow files for build, test, release, and training automation. The project is independently implemented; external engines may be used as opponents or for benchmarking, not as replacement search/evaluation code or SNN3 training labels.
