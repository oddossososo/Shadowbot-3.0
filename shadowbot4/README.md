# Shadowbot 4.0 — Windows x64

Standalone UCI chess engine build for 64-bit Windows.

## Build artifact

The GitHub Actions artifact `shadowbot4-win64-standalone` contains:
- `shadowbot4-win64.exe`
- This README

The Windows build uses the MinGW-w64 UCRT64 toolchain and requests static runtime linking. The CI smoke test and runtime dependency check must pass before this build can be described as DLL-independent.

## UCI

Supported commands include `uci`, `isready`, `ucinewgame`, `position`, `go`, `stop`, and `quit`.

## Neural network

No trained SBNNUE3 network is currently bundled. Until a validated self-play model is produced and embedded, the engine uses its handcrafted evaluation unless an external compatible network is loaded with `EvalFile`.

## Validation status

A successful build is not a CCRL or CEGT rating. Rating-list acceptance and playing strength require independent testing and cannot be guaranteed by CI.
