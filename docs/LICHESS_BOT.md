# Marlin Lichess Bot

Lichess provides games and move submission. Python (bot.py) validates game state and manages the API. The C++ Marlin engine searches each FEN and returns a UCI move; Python independently checks legality before submission.

## Build locally

Install CMake, a C++20 compiler, and Python dependencies:

    cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
    cmake --build build --config Release
    python -m pip install -r requirements.txt

CMake fetches the MIT-licensed Disservin chess-library at a pinned commit for move generation and board representation. Marlin's evaluation, alpha-beta search, and UCI interface are original project code.

Run the bot:

    export LICHESS_TOKEN="your bot token"
    export MARLIN_ENGINE_PATH="build/marlin"
    export MARLIN_DEPTH=4
    python bot.py

## GitHub Actions

Add a repository secret named LICHESS_TOKEN with Lichess scopes bot:play, challenge:read, and challenge:write. Open Actions > Marlin Lichess Bot > Run workflow. The workflow builds C++ Marlin before starting Python.

The bot accepts casual standard chess challenges with at least 60 seconds base time. It declines rated games, variants, and faster controls.

## Current strength

This is an early original engine, not Stockfish-strength. It uses material and simple piece-square evaluation, alpha-beta negamax, and capture quiescence. Default search depth is 4 plies. It does not yet have a transposition table, iterative deepening, opening book, tablebases, or advanced evaluation.