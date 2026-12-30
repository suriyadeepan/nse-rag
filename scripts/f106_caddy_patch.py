"""Make the Caddy uploads fix permanent on EC2 (idempotent, safe to re-run).

Old site-level ``request_body max_size 64KiB`` sits on the whole site and
kills real uploads to /api/ingest (F10.6 live lesson). This patch:
- removes the site-level limit,
- adds a 64KiB limit inside the generic handle (normal traffic unchanged),
- adds an @ingest handle with a 16MB limit proxying to the demo container
  on loopback :18001 (only the authenticated upload path gets big bodies).
A backup is kept next to the file (only the first time). Prints CHANGED or
UNCHANGED. Used by scripts/f106_1_spin_up.sh; runs on the EC2 host.
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

INGEST_HANDLE = (
    "\t@ingest path /api/ingest\n"
    "\thandle @ingest {\n"
    "\t\trequest_body {\n"
    "\t\t\tmax_size 16MB\n"
    "\t\t}\n"
    "\t\treverse_proxy 127.0.0.1:18001\n"
    "\t}\n"
    "\n"
)

SITE_LIMIT = "\trequest_body {\n\t\tmax_size 64KiB\n\t}\n\n"
GENERIC_LIMIT = "\t\trequest_body {\n\t\t\tmax_size 64KiB\n\t\t}\n"


def patch(text: str) -> str:
    if "@ingest" in text:
        return text
    if SITE_LIMIT not in text:
        raise ValueError("site-level request_body block not found; refusing to guess")
    text = text.replace(SITE_LIMIT, "", 1)
    anchor = "\thandle {\n"
    if anchor not in text:
        raise ValueError("generic handle block not found; refusing to guess")
    text = text.replace(anchor, INGEST_HANDLE + anchor + GENERIC_LIMIT, 1)
    return text


def main(argv: list[str]) -> int:
    path = Path(argv[1] if len(argv) > 1 else "/etc/caddy/Caddyfile")
    original = path.read_text()
    patched = patch(original)
    if patched == original:
        print("UNCHANGED (ingest handle already present):", path)
        return 0
    backup = path.with_name(path.name + ".pre-f106scripts")
    if not backup.exists():
        shutil.copy2(path, backup)
    path.write_text(patched)
    print("CHANGED (backup at %s): %s" % (backup, path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))


def set_generic_proxy(text: str, port: int) -> str:
    """Point the generic (last) reverse_proxy at 127.0.0.1:<port>.

    Demo ON  -> 18001 (the demo container serves /ui + /api/query).
    Demo OFF -> 8000  (prod container, the normal state).
    Only the generic handle's proxy line changes; @ingest is untouched.
    """
    lines = text.splitlines(keepends=True)
    idx = [i for i, ln in enumerate(lines) if "reverse_proxy 127.0.0.1:" in ln]
    if not idx:
        raise ValueError("no reverse_proxy line found; refusing to guess")
    i = idx[-1]
    import re as _re
    lines[i] = _re.sub(r"127\.0\.0\.1:\d+", "127.0.0.1:" + str(port), lines[i])
    return "".join(lines)
