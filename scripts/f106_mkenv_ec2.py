"""Runs ON the EC2 host (copied there by f106_1_spin_up.sh). Makes the
throwaway demo login token + env file for the demo container.

Reads the real app secrets from Secrets Manager via IMDS (the normal
loader), generates a fresh token, stores its SHA-256 in the env file
(so the app accepts it), and writes the token itself to a second file.
Secret values are never printed. Both files are deleted by the spin-up
script right after the container starts; the token is copied to the
Mac (~/.f106-demo-token, mode 600).
"""
from __future__ import annotations

import hashlib
import os
import secrets
import sys

LOAD_SECRETS_DIR = os.path.expanduser("~/work/f105build/infra/ec2")
sys.path.insert(0, LOAD_SECRETS_DIR)

from load_secrets import fetch_secret, get_instance_credentials, get_region, resolve_env  # noqa: E402

ENV_PATH = "/tmp/f106demo.env"
TOKEN_PATH = "/tmp/f106token"


def main() -> int:
    creds = get_instance_credentials()
    region = get_region()
    env = resolve_env(lambda name: fetch_secret(name, creds, region))
    token = secrets.token_hex(32)
    env["NSE_RAG_API_KEY_SHA256"] = hashlib.sha256(token.encode()).hexdigest()
    # Cloud cannot reach the home PAIL server: queries must use OpenCode.
    env["EMBEDDING_BASE_URL"] = "https://opencode.ai/inference/go/openai/v1"
    env["EMBEDDING_MODEL"] = "qwen3-embedding-8b"
    env["EMBEDDING_DIMENSIONS"] = "768"
    env["NSE_INDEX_BACKEND"] = "qdrant"
    env["QDRANT_URL"] = "http://nse-qdrant-f105:6333"
    env["QDRANT_COLLECTION"] = "f104_chunks_768_u8"  # F10.7a
    env["NSE_MANUAL_QUEUE_PAGE"] = "0"
    with open(ENV_PATH, "w") as fh:
        for key in sorted(env):
            fh.write(key + "=" + env[key] + "\n")
    os.chmod(ENV_PATH, 0o600)
    with open(TOKEN_PATH, "w") as fh:
        fh.write(token)
    os.chmod(TOKEN_PATH, 0o600)
    print("demo env + token written (values not printed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
