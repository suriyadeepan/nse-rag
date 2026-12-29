"""Tests for infra/ec2/load_secrets.py: signing, env mapping, no value leakage."""

import importlib.util
import io
import json
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "infra" / "ec2" / "load_secrets.py"
spec = importlib.util.spec_from_file_location("load_secrets", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

FAKE = "sk-FAKE-SECRET-DO-NOT-PRINT"
CREDS = {"access_key": "AKIAEXAMPLE", "secret_key": "secretkey", "token": "sessiontoken"}
NOW = datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)


def test_sign_headers_sigv4_shape():
    body = b'{"SecretId": "nse-rag/openai-api-key"}'
    headers = mod.sign_headers("POST", "https://secretsmanager.ap-south-1.amazonaws.com/", body, "ap-south-1", CREDS, NOW)
    assert headers["X-Amz-Date"] == "20261218T000000Z"
    assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE/20261218/ap-south-1/secretsmanager/aws4_request")
    assert "SignedHeaders=content-type;host;x-amz-date;x-amz-target" in headers["Authorization"]
    assert headers["X-Amz-Target"] == "secretsmanager.GetSecretValue"
    assert headers["X-Amz-Security-Token"] == "sessiontoken"
    again = mod.sign_headers("POST", "https://secretsmanager.ap-south-1.amazonaws.com/", body, "ap-south-1", CREDS, NOW)
    assert again["Authorization"] == headers["Authorization"]


def test_fetch_secret_reads_secret_string_without_leaking_in_errors():
    def opener(method, url, data=None, headers=None):
        assert json.loads(data) == {"SecretId": "nse-rag/openai-api-key"}
        assert FAKE not in str(headers.values())

        class Resp:
            def read(self):
                return json.dumps({"SecretString": FAKE}).encode()

        return Resp()

    assert mod.fetch_secret("nse-rag/openai-api-key", CREDS, "ap-south-1", opener=opener, now=NOW) == FAKE


def test_fetch_secret_http_error_names_secret_not_value():
    def opener(method, url, data=None, headers=None):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(b'{"__type": "AccessDeniedException"}'))

    with pytest.raises(mod.SecretError) as excinfo:
        mod.fetch_secret("nse-rag/cohere-api-key", CREDS, "ap-south-1", opener=opener, now=NOW)
    message = str(excinfo.value)
    assert "nse-rag/cohere-api-key" in message and "403" in message
    assert FAKE not in message


def test_resolve_env_maps_names_and_skips_missing_optional(capsys):
    def fetcher(name):
        if name.endswith("cohere-api-key"):
            raise mod.SecretError("missing " + name)
        return FAKE

    env = mod.resolve_env(fetcher)
    assert env == {"OPENAI_API_KEY": FAKE, "NSE_RAG_API_KEY_SHA256": FAKE, "EMBEDDING_API_KEY": FAKE}
    assert FAKE not in capsys.readouterr().out


def test_resolve_env_required_failure_propagates_without_value():
    def fetcher(name):
        raise mod.SecretError("missing " + name)

    with pytest.raises(mod.SecretError):
        mod.resolve_env(fetcher)


def test_report_check_prints_names_only(capsys):
    code = mod.report_check(lambda name: FAKE)
    out = capsys.readouterr().out
    assert code == 0
    assert "OPENAI_API_KEY (nse-rag/openai-api-key): OK" in out
    assert "COHERE_API_KEY (nse-rag/cohere-api-key): OK" in out
    assert FAKE not in out


def test_report_check_required_failure_exit_1(capsys):
    def fetcher(name):
        if "openai" in name:
            raise mod.SecretError("missing " + name)
        return FAKE

    assert mod.report_check(fetcher) == 1
    assert FAKE not in capsys.readouterr().out


def test_main_check_only_and_exec(monkeypatch, capsys):
    monkeypatch.setattr(mod, "get_instance_credentials", lambda token=None: CREDS)
    monkeypatch.setattr(mod, "get_region", lambda token=None: "ap-south-1")
    monkeypatch.setattr(mod, "fetch_secret", lambda name, creds, region, **kw: FAKE)
    assert mod.main(["--check-only"]) == 0
    assert FAKE not in capsys.readouterr().out

    seen = {}

    def fake_exec(file, argv, env):
        seen.update(file=file, argv=argv, env=dict(env))
        raise SystemExit(0)

    monkeypatch.setattr(mod.os, "execvpe", fake_exec)
    with pytest.raises(SystemExit):
        mod.main(["--", "uv", "run", "nse-rag", "query", "what is SEBI?"])
    assert seen["argv"][0] == "uv"
    assert seen["env"]["OPENAI_API_KEY"] == FAKE
    assert seen["env"]["COHERE_API_KEY"] == FAKE


def test_opencode_secret_maps_to_embedding_api_key():
    assert mod.SECRET_ENV_MAP["nse-rag/opencode-api-key"] == "EMBEDDING_API_KEY"
    assert "nse-rag/opencode-api-key" in mod.OPTIONAL_SECRETS
