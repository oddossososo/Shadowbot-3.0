# Shadowbot Lichess Bot

Lichess provides games and move submission. Python (bot.py) manages the API and validates returned moves. It sends Shadowbot the initial position, complete move history, and current white/black clocks and increments. The C++ engine searches through UCI and Python independently checks legality before submission.

## Build locally

Install CMake, a C++20 compiler, and Python dependencies:

    cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
    cmake --build build --config Release
    python -m pip install -r requirements.txt

CMake fetches the MIT-licensed Disservin chess-library at a pinned commit for move generation and board representation. Shadowbot's evaluation, search, transposition table, repetition tracking, and UCI interface are original project code.

Run the bot:

    export LICHESS_TOKEN="your bot token"
    export SHADOWBOT_ENGINE_PATH="build/shadowbot"
    python bot.py

The engine manages its search depth from the supplied clocks and increments, reserving approximately 200 ms for network and move submission. No fixed bot depth is configured.

## GitHub Actions

Add a repository secret named LICHESS_TOKEN with Lichess scopes bot:play, challenge:read, and challenge:write. Open Actions > Shadowbot Lichess Bot > Run workflow. The workflow builds C++ Shadowbot before starting Python.

The bot accepts casual standard chess challenges with at least 60 seconds base time. It declines rated games, variants, and faster controls.

## Current strength

This is an early original engine, not Stockfish-strength, and no playing-strength rating has been measured. Search currently includes iterative deepening (up to 64 plies), PVS, aspiration windows, a configurable 1–1024 MB transposition table (64 MB default), twofold search repetition detection, 50-move and insufficient-material draws, quiescence, and clock-managed search. Evaluation remains material plus simple piece-square terms. It does not currently include NNUE, an opening book, or tablebases.
