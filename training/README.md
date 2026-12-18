# Shadowbot three-teacher NNUE training

Shadowbot now has a custom 768-feature / 32-hidden-unit NNUE evaluator. When a valid
`shadowbot.nnue` is present, the C++ engine uses it for evaluation. Otherwise it
continues using the existing handcrafted evaluator.

## Teacher mix

Training labels are the weighted centipawn consensus of three UCI engines:

- Stockfish 19: **50%**
- Lc0: **30%**
- Reckless: **20%**

All teachers analyse each sampled PGN position. Their scores are converted to the
side-to-move perspective, clipped to a stable range, and combined using the weights
above. The trainer requires all three teachers; it does not silently substitute one
engine for another.

## Build the teacher image

```sh
docker build -f Dockerfile.training -t shadowbot-teachers .
```

The image builds Stockfish 19, Lc0 with its CPU/BLAS backend, and Reckless. Lc0 also
needs a compatible network file. Supply that file when running training:

```sh
docker run --rm \
  -v "$PWD:/data" \
  -e LC0_WEIGHTS_PATH=/data/lc0-network.pb.gz \
  shadowbot-teachers \
  /data/games.pgn --output /data/shadowbot.nnue --depth 8 --positions 20000
```

Put a PGN training corpus at `games.pgn` and the Lc0 network at
`lc0-network.pb.gz` in the mounted directory. For better coverage, use a large,
varied PGN corpus rather than a handful of games. Increase depth, positions and
epochs gradually; training time depends on CPU speed and teacher search cost.

## Load the network

The live bot checks `SHADOWBOT_NNUE_PATH` (default: `shadowbot.nnue`) when it
starts its C++ engine and passes the UCI `NNUEFile` option if the file exists.
Deploy the generated file alongside the engine, or set that environment variable
to its location.

The existing `SHADOWBOT_EVAL_WEIGHTS_PATH` file also controls the NNUE output
scale through its `nnue` property (500–1500; 1000 is neutral). This is a runtime
calibration multiplier, separate from the three teacher-training weights.

## Validation

After training, check the engine log for `Shadowbot NNUE loaded`. If the file is
missing or has the wrong format, the engine keeps its handcrafted evaluator.
The network is a first compact NNUE implementation; it must still be benchmarked
against the fallback evaluator and tested in games before treating it as stronger.
