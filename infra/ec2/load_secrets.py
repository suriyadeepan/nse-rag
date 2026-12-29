"""Fetch NSE RAG secrets from AWS Secrets Manager and run a command with them.

EC2 startup helper (F007 R006/A011). Credentials come from the instance
role via IMDSv2; values are placed only in the child process environment
and are never printed, logged, or written to disk. `.env` is never copied
to the instance. Stdlib-only (the instance has no AWS CLI / boto3).

Usage:
  load_secrets.py --check-only
  load_secrets.py -- uv run nse-rag query "..." --mode hybrid
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Callable

SECRET_ENV_MAP = {
    "nse-rag/openai-api-key": "OPENAI_API_KEY",
    "nse-rag/cohere-api-key": "COHERE_API_KEY",
    "nse-rag/api-key-sha256": "NSE_RAG_API_KEY_SHA256",
    "nse-rag/opencode-api-key": "EMBEDDING_API_KEY",  # F10.5 A005
}
REQUIRED_SECRETS = ("nse-rag/openai-api-key",)
OPTIONAL_SECRETS = ("nse-rag/cohere-api-key", "nse-rag/api-key-sha256", "nse-rag/opencode-api-key")
IMDS_BASE = "http://169.254.169.254"
USER_AGENT = "nse-rag-load-secrets/1.0"


class SecretError(RuntimeError):
    """Error carrying only the secret NAME and status, never the value."""


def _http(method: str, url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 10):
    request = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    request.add_header("User-Agent", USER_AGENT)
    return urllib.request.urlopen(request, timeout=timeout)


def _imds_token() -> str:
    response = _http(
        "PUT",
        IMDS_BASE + "/latest/api/token",
        headers={"X-aws-ec2-metadata-token-ttl-seconds": "300"},
    )
    return response.read().decode("utf-8")


def _imds_get(path: str, token: str) -> bytes:
    return _http("GET", IMDS_BASE + path, headers={"X-aws-ec2-metadata-token": token}).read()


def get_instance_credentials(token: str | None = None) -> dict:
    token = token or _imds_token()
    role = _imds_get("/latest/meta-data/iam/security-credentials/", token).decode("utf-8").strip()
    if not role:
        raise SecretError("no IAM role attached to this instance (IMDS returned empty role name)")
    data = json.loads(_imds_get("/latest/meta-data/iam/security-credentials/" + role, token))
    return {
        "access_key": data["AccessKeyId"],
        "secret_key": data["SecretAccessKey"],
        "token": data.get("Token", ""),
    }


def get_region(token: str | None = None) -> str:
    env_region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
    if env_region:
        return env_region
    token = token or _imds_token()
    return _imds_get("/latest/meta-data/placement/region", token).decode("utf-8").strip()


def _hmac(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def sign_headers(method: str, url: str, body: bytes, region: str, creds: dict, now: datetime) -> dict:
    """Build SigV4 Authorization headers for a Secrets Manager JSON-RPC call."""
    service = "secretsmanager"
    host = "secretsmanager." + region + ".amazonaws.com"
    amzdate = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = now.strftime("%Y%m%d")
    payload_hash = hashlib.sha256(body).hexdigest()
    signed_headers = "content-type;host;x-amz-date;x-amz-target"
    canonical_headers = (
        "content-type:application/x-amz-json-1.1\nhost:" + host
        + "\nx-amz-date:" + amzdate + "\nx-amz-target:secretsmanager.GetSecretValue\n"
    )
    canonical_request = "\n".join([method, "/", "", canonical_headers, signed_headers, payload_hash])
    scope = datestamp + "/" + region + "/" + service + "/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amzdate,
        scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])
    signing_key = _hmac(("AWS4" + creds["secret_key"]).encode("utf-8"), datestamp)
    signing_key = _hmac(signing_key, region)
    signing_key = _hmac(signing_key, service)
    signing_key = _hmac(signing_key, "aws4_request")
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    headers = {
        "Content-Type": "application/x-amz-json-1.1",
        "X-Amz-Date": amzdate,
        "X-Amz-Target": "secretsmanager.GetSecretValue",
        "Authorization": (
            "AWS4-HMAC-SHA256 Credential=" + creds["access_key"] + "/" + scope
            + ", SignedHeaders=" + signed_headers + ", Signature=" + signature
        ),
    }
    if creds.get("token"):
        headers["X-Amz-Security-Token"] = creds["token"]
    return headers


def fetch_secret(secret_name: str, creds: dict, region: str, opener: Callable = _http, now: datetime | None = None) -> str:
    body = json.dumps({"SecretId": secret_name}).encode("utf-8")
    url = "https://secretsmanager." + region + ".amazonaws.com/"
    headers = sign_headers("POST", url, body, region, creds, now or datetime.now(timezone.utc))
    try:
        response = opener("POST", url, data=body, headers=headers)
        payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("__type", "")
        except Exception:
            detail = ""
        raise SecretError("GetSecretValue failed for " + secret_name + " (HTTP " + str(exc.code) + " " + detail + ")") from None
    except Exception as exc:
        raise SecretError("GetSecretValue failed for " + secret_name + " (" + type(exc).__name__ + ")") from None
    value = payload.get("SecretString")
    if not value:
        raise SecretError("GetSecretValue returned no SecretString for " + secret_name + " (seed the value first)")
    return value


def resolve_env(fetcher: Callable[[str], str]) -> dict:
    """Fetch required+optional secrets into an env dict. Values stay in memory only."""
    env = {}
    for name in REQUIRED_SECRETS:
        env[SECRET_ENV_MAP[name]] = fetcher(name)
    for name in OPTIONAL_SECRETS:
        try:
            env[SECRET_ENV_MAP[name]] = fetcher(name)
        except SecretError:
            print("warning: optional secret unavailable, continuing without it: " + name, file=sys.stderr)
    return env


def report_check(fetcher: Callable[[str], str]) -> int:
    """--check-only validation: print secret/env NAMES and OK/FAIL, never values."""
    ok = True
    for name in REQUIRED_SECRETS + OPTIONAL_SECRETS:
        try:
            fetcher(name)
            print(SECRET_ENV_MAP[name] + " (" + name + "): OK")
        except SecretError as exc:
            print(SECRET_ENV_MAP[name] + " (" + name + "): FAIL - " + str(exc))
            if name in REQUIRED_SECRETS:
                ok = False
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    check_only = False
    if argv[:1] == ["--check-only"]:
        check_only = True
        argv = argv[1:]
    elif argv[:1] == ["--"]:
        argv = argv[1:]
    if not check_only and not argv:
        print("usage: load_secrets.py [--check-only | -- <command...>]", file=sys.stderr)
        return 2
    try:
        creds = get_instance_credentials()
        region = get_region()
    except Exception as exc:
        print("error: could not obtain instance credentials/region (" + type(exc).__name__ + ")", file=sys.stderr)
        return 1
    fetcher = lambda name: fetch_secret(name, creds, region)  # noqa: E731
    if check_only:
        return report_check(fetcher)
    try:
        secrets_env = resolve_env(fetcher)
    except SecretError as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 1
    env = dict(os.environ)
    env.update(secrets_env)
    os.execvpe(argv[0], argv, env)
    return 127  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())
