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

No trained SBNNUE3 network is currently bundled. The SBNNUE3 training workflow exports an engine-loadable candidate as `shadowbot4-sbnnue3-candidate.nnue` and verifies it by loading it through UCI. To use that artifact, place it at `training/artifacts/shadowbot4-sbnnue3-candidate.nnue` or set `SHADOWBOT_NNUE_PATH` to its location; the Lichess bot passes it to the engine through the supported `EvalFile` option. Without a network file, the engine uses its handcrafted evaluation.

## Validation status

A successful build is not a CCRL or CEGT rating. Rating-list acceptance and playing strength require independent testing and cannot be guaranteed by CI.
