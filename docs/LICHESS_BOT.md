# Running Marlin on Lichess

## GitHub Actions setup

1. In **Settings → Secrets and variables → Actions**, create the repository secret
   named `LICHESS_TOKEN`. Give the token these scopes: `bot:play`, `challenge:read`,
   and `challenge:write` (game play, incoming challenges, and accepting/declining).
   The token is never
   written into the repository or printed by the workflow.
2. Open **Actions → Marlin Lichess Bot → Run workflow**.
3. Keep the workflow running to receive challenges. GitHub-hosted jobs have a
   time limit, so restart the workflow after it stops.

The workflow is manual on purpose: it does not unexpectedly start a bot session
on every push.

## Current playing strength

The current bot is a **connectivity and legal-play prototype**. It uses the
Python `python-chess` library for legal move generation and an original,
two-ply material/positional evaluator in `bot.py`. It does not yet call the
C++ Marlin executable: the current C++ UCI shell still has no search and returns
`bestmove 0000`. Do not describe this prototype as Stockfish-level or as the
finished Marlin engine.

For safe testing it accepts only casual, standard-chess challenges with a base
time control of at least 60 seconds. It declines rated, variant, and faster
challenges. Test against a friend or a casual challenge first.

## Local run

Install Python 3.12, then:

```sh
python -m pip install -r requirements.txt
export LICHESS_TOKEN="your-token"
python bot.py
```

Never commit the token, paste it into source code, or print it in logs.
