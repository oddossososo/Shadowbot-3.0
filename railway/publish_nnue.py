#!/usr/bin/env python3
"""Publish a validated NNUE artifact to the repository using GitHub's Contents API."""
from __future__ import annotations
import base64
import os
import sys
import time
from pathlib import Path

import requests


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: publish_nnue.py PATH")
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise SystemExit("GITHUB_TOKEN is required")
    repo = os.environ.get("GITHUB_REPOSITORY", "oddossososo/Shadowbot-4.0")
    branch = os.environ.get("GITHUB_BRANCH", "shadowbot4-nnue3-search")
    target = os.environ.get("NNUE_REPO_PATH", "training/artifacts/shadowbot-sbnnue2.nnue")
    path = Path(sys.argv[1])
    content = path.read_bytes()
    if not content.startswith(b"SBNNUE2\x00"):
        raise ValueError("Refusing to publish an invalid SBNNUE2 artifact")
    api = f"https://api.github.com/repos/{repo}/contents/{target}"
    session = requests.Session()
    session.headers.update({
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    payload = {
        "message": f"Publish Railway-trained Shadowbot NNUE ({time.strftime('%Y-%m-%d')})",
        "content": base64.b64encode(content).decode("ascii"),
        "branch": branch,
    }
    for attempt in range(1, 6):
        current = session.get(api, params={"ref": branch}, timeout=30)
        if current.status_code == 200:
            current_json = current.json()
            existing = current_json.get("content", "").replace("\n", "")
            try:
                if base64.b64decode(existing) == content:
                    print(f"NNUE already current at {repo}/{target}; no commit needed")
                    return 0
            except Exception:
                pass
            payload["sha"] = current_json["sha"]
        elif current.status_code == 404:
            payload.pop("sha", None)
        else:
            current.raise_for_status()
        response = session.put(api, json=payload, timeout=120)
        if response.status_code in (200, 201):
            print(f"Published validated NNUE to {repo}/{target} on {branch}")
            return 0
        if response.status_code not in (409, 422):
            response.raise_for_status()
        print(f"GitHub update race (attempt {attempt}/5); refreshing file SHA", flush=True)
        time.sleep(attempt * 3)
    raise RuntimeError("Could not publish NNUE after five safe attempts")


if __name__ == "__main__":
    raise SystemExit(main())
