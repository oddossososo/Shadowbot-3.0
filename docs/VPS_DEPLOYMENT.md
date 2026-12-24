# Shadowbot 3.0: persistent VPS hosting

## Why this deployment model

GitHub Actions is used for builds, smoke tests, and deployment. It is **not** used as the always-on chess-bot process. GitHub-hosted runners are temporary, have job-duration and monthly-minute limits, and are not intended to host a permanent production service.

The bot runs as a Docker Compose service on a Linux VPS. Docker restarts it after a process or host restart, and a named volume preserves its local learning data. GitHub Actions deploys new commits over SSH after the production image has built and passed smoke tests.

Keep the existing Railway service available until the VPS has passed a live Lichess game test. Do not run both copies of the bot against the same Lichess account at once.

## 1. Prepare a Linux VPS

Use an Ubuntu 24.04 (or compatible) VPS. A small 2-vCPU / 2-GB instance is a reasonable starting point; monitor CPU, memory, and Stockfish move times and resize if needed.

Install Docker, the Compose plugin, and Git:

```sh
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 git
sudo systemctl enable --now docker
sudo usermod -aG docker "$USER"
```

Log out and back in so the Docker group membership applies. Make sure the VPS firewall allows SSH (port 22). Shadowbot does not need an inbound public game port.

## 2. Give the VPS read-only access to the repository

Create a dedicated SSH deploy key on the VPS and add its **public** key to the repository as a read-only Deploy Key:

```sh
ssh-keygen -t ed25519 -C shadowbot-vps-readonly -f ~/.ssh/shadowbot_repo
```

Configure SSH on the VPS to use that key for github.com, then test:

```sh
ssh -T git@github.com
```

Clone the repository:

```sh
sudo mkdir -p /opt/shadowbot
sudo chown "$USER":"$USER" /opt/shadowbot
git clone git@github.com:oddossososo/Shadowbot-3.0.git /opt/shadowbot
cd /opt/shadowbot
```

The deploy key should have read-only repository access. The separate key used by GitHub Actions to log in to the VPS is configured in the next section.

## 3. Add the Lichess token on the VPS

Create a root-owned environment file. Do not commit it to Git:

```sh
sudo install -d -m 700 /etc/shadowbot
sudo nano /etc/shadowbot/shadowbot.env
sudo chmod 600 /etc/shadowbot/shadowbot.env
sudo chown root:root /etc/shadowbot/shadowbot.env
```

Put the raw Lichess BOT token in the file:

```dotenv
LICHESS_TOKEN=your_raw_lichess_bot_token
```

Do not add quotes or a `Bearer ` prefix. Add other optional settings here only when needed, such as `STOCKFISH_THREADS`, `STOCKFISH_HASH_MB`, `SHADOWBOT_CHALLENGE_USER`, and `SHADOWBOT_CHALLENGE_INTERVAL_SECONDS`.

The Compose service mounts a persistent Docker volume at `/data`; the learning module stores its local data under `/data/shadowbot-learning`.

## 4. Test the service once manually

From `/opt/shadowbot`:

```sh
docker compose up -d --build
docker compose logs -f --tail=100 shadowbot
```

Check that the log shows successful Lichess BOT authentication, the expected Stockfish NNUE engine, and a connected event stream. Then play a test game and confirm Shadowbot submits legal moves.

Useful commands:

```sh
docker compose ps
docker compose logs --tail=200 shadowbot
docker compose restart shadowbot
```

## 5. Configure GitHub Actions deployment

Create an SSH key pair for Actions to log in to the VPS (this is **not** the repository read-only deploy key):

```sh
ssh-keygen -t ed25519 -C shadowbot-actions-deploy -f shadowbot_actions
```

Append `shadowbot_actions.pub` to the VPS user's `~/.ssh/authorized_keys`. Verify the private key can log in from a trusted machine before adding it to GitHub.

Obtain the VPS SSH host key and verify its fingerprint against the server before trusting it:

```sh
ssh-keyscan -H YOUR_VPS_HOST
```

In GitHub repository **Settings → Secrets and variables → Actions**, add these repository secrets:

- `VPS_HOST`: VPS hostname or IP address.
- `VPS_USER`: Linux user that can run Docker Compose.
- `VPS_SSH_KEY`: private key `shadowbot_actions` (never the .pub file).
- `VPS_KNOWN_HOSTS`: verified host-key line(s) for the VPS.
- `VPS_DEPLOY_PATH`: absolute checkout path, e.g. `/opt/shadowbot`.

Add the repository Actions variable `VPS_DEPLOY_ENABLED` and set it to `true` only after all five secrets are configured and the manual Docker Compose test succeeded.

After the secrets and variable are ready, open **Actions → Shadowbot VPS Deploy → Run workflow** for the first deployment. Later pushes to the tracked production files deploy automatically. The `Shadowbot VPS Deploy` workflow:
1. Builds the production Docker image on a GitHub-hosted runner.
2. Checks Python syntax and starts the C++ UCI engine for a smoke test.
3. If validation passes, connects to the VPS over SSH, fetches `main`, and runs `docker compose up -d --build`.

The workflow has a concurrency group so two deployments do not update the production service at the same time. It does not run the bot process on GitHub Actions.

## 6. Cut over safely from Railway

1. Confirm the VPS service is healthy and can complete a Lichess test game.
2. Stop the Railway service before leaving the VPS instance running, so only one bot instance uses the Lichess account.
3. Watch VPS logs and verify scheduled challenges and game recovery behave as expected.
4. Keep Railway configuration intact until the VPS has been stable for a while; it can remain a rollback option, but do not run both instances simultaneously.

## Important limits and recovery

- A VPS is the always-on host; GitHub Actions is only CI/CD.
- Docker Compose uses `restart: unless-stopped`, so it restarts the bot after process/host restarts when Docker is enabled.
- The named Docker volume keeps local learning files across container rebuilds. Back up that volume separately; a Docker volume is not an off-site backup.
- A VPS reboot or network outage can still interrupt an active chess game. No hosting arrangement can promise zero downtime.
- This deployment workflow does not create a self-dispatch chain of six-hour GitHub-hosted jobs and does not require a workflow-dispatch PAT.
- Never paste Lichess tokens or private SSH keys into chat, source files, or workflow logs.
