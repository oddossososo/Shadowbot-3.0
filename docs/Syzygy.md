# Shadowbot Syzygy setup

Shadowbot uses two separate tablebase paths on GitHub Actions:

- **3–5 pieces locally:** Fathom maps the downloaded Lichess `.rtbw` (WDL) and `.rtbz` (DTZ) files from the Actions workspace. Root searches use Fathom's DTZ root probe; search nodes use WDL probes.
- **6–7 pieces remotely:** `bot.py` asks `https://tablebase.lichess.ovh/standard` for a move. Requests are serialized, cached by FEN, and retried only after a 60-second wait on HTTP 429.

The workflow downloads the 145 WDL and 145 DTZ files sequentially with Wget's wait/random-wait options. It verifies the file counts and total size before building the engine, then caches the `syzygy/` directory between runs. It does not use download accelerators or parallel download streams.

## UCI options

```text
setoption name SyzygyPath value syzygy
setoption name SyzygyProbeLimit value 5
setoption name SyzygyProbeDepth value 1
setoption name Syzygy50MoveRule value true
```

`SyzygyProbeLimit` accepts 0–7, but the Actions job only installs the 3–5-piece set, so the effective local maximum is five. `SyzygyProbeDepth` controls in-search WDL probes; root DTZ probing is performed once at the root. When `Syzygy50MoveRule` is enabled, the in-search WDL probe is conservative and skips nodes with a non-zero halfmove clock because Fathom's public WDL wrapper requires a zero clock. Root DTZ probing receives the actual halfmove clock.

## Verification

The Actions workflow runs `tests/test_syzygy.py` against:
- Lucena rook-and-pawn win
- Philidor rook-and-pawn draw
- KBN versus king
- Six- and seven-piece remote API positions
- A six-piece root that reaches five-piece child positions, confirming in-search WDL probes

For each position it checks the local tablebase result, asks Shadowbot for a root move, verifies that the move preserves the optimal WDL result, and compares that move with Lichess's independently returned optimal move category.

A successful source commit is not proof of a working integration: the CMake build and the endgame verification step must pass in GitHub Actions before merging.