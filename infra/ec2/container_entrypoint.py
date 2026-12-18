"""Container entrypoint: inject Secrets Manager env (F007 loader) then exec uvicorn.

If OPENAI_API_KEY is already in the environment (local runs), pass through
unchanged. Otherwise fetch via the stdlib IMDSv2+SigV4 loader so no secret
is ever baked into the image or written to disk. Values are never printed.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from load_secrets import fetch_secret, get_instance_credentials, get_region, resolve_env  # noqa: E402


def main() -> int:
    if "OPENAI_API_KEY" not in os.environ:
        creds = get_instance_credentials()
        region = get_region()
        env = resolve_env(lambda name: fetch_secret(name, creds, region))
        os.environ.update(env)
    os.execvp(
        sys.executable,
        [sys.executable, "-m", "uvicorn", "nse_rag.api:app", "--host", "0.0.0.0", "--port", os.environ.get("NSE_PORT", "8000")],
    )
    return 127  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())
