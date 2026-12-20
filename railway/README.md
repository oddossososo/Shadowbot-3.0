# Railway persistent NNUE trainer

This is a persistent Railway worker for Shadowbot's offline self-play + teacher
NNUE training. It is not a web server and does not need a public domain.

## Railway service setup

1. In the existing Shadowbot Railway project, create a **separate** service named
   `Shadowbot-Trainer` from this repository. Do not replace the existing
   `Marlin-2.0` live-bot service.
2. Set the Dockerfile path / `RAILWAY_DOCKERFILE_PATH` variable to
   `Dockerfile.railway`.
3. Add a Railway Volume mounted at `/data`. The volume stores PGNs, teacher
   datasets, trained networks, stage markers and logs across deployments.
4. Set the restart policy to **On Failure** (use the highest retry count your
   plan permits). Keep Serverless/App Sleep disabled.
5. Deploy. The worker automatically starts the current ISO week cycle and
   checks for the next weekly cycle after completion.

## Required and optional variables

- `GITHUB_TOKEN`: recommended; a fine-grained GitHub token with Contents
  read/write permission for `oddossososo/Shadowbot-3.0`. Publishes the validated
  NNUE to `training/artifacts/shadowbot-sbnnue2.nnue`, triggering the repo's
  normal deployment/build workflows.
- `GITHUB_REPOSITORY`: defaults to `oddossososo/Shadowbot-3.0`.
- `GITHUB_BRANCH`: defaults to `main`.
- `PGN_URL`: optional HTTPS PGN corpus. Self-play is generated even when blank.
- `LC0_WEIGHTS_URL`: optional compatible Lc0 network. Triumviratus is the
  fallback if Lc0 cannot start or analyse.
- `SELFPLAY_GAMES`: default 32.
- `SELFPLAY_DEPTH`: default 8.
- `MAX_POSITIONS`: default 20000.
- `TEACHER_DEPTH`: default 12.
- `TRAIN_EPOCHS`: default 24.
- `GAUNTLET_ROUNDS`: default 10.

## Recovery behavior

The worker uses the mounted volume as its source of truth. Completed stages
have atomic marker files. If Railway restarts or redeploys the container, the
worker skips completed stages and continues from the first unfinished stage.
Self-play PGNs, teacher datasets and the final NNUE are written under
`/data/runs/YYYY-Www`; the latest validated network is also copied to
`/data/latest`.

NNUE training writes an atomic optimizer/model checkpoint after every epoch.
If the process restarts during training, it reloads the model, optimizer,
best-validation weights, epoch counter and random-generator state from that
checkpoint. The current teacher-dataset builder writes its JSONL atomically at
the end of the dataset stage; if that stage is interrupted, it is rebuilt from
the preserved PGN rather than using a partial dataset. Keep the service on one
replica so only one training process owns the volume. A file lock prevents
accidental duplicate workers.

## Important

A Railway persistent service avoids GitHub Actions' per-job six-hour timeout,
but no hosting provider can promise that a process will never restart.
Persistent volume storage and stage markers protect completed work. Railway
compute and storage are usage-billed; review the project's usage and plan
before leaving a worker running continuously.
