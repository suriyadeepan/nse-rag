"""F09.7 text check: open each downloaded pilot PDF with PyMuPDF and
record page count and extracted text length. No text is stored."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import fitz  # noqa: E402

from nse_rag.manifest import Manifest  # noqa: E402
from nse_rag.schema import IngestStatus  # noqa: E402


def check_file(path: Path) -> dict:
    try:
        with fitz.open(path) as doc:
            chars = sum(len(page.get_text()) for page in doc)
            return {"path": str(path), "pages": len(doc), "text_chars": chars, "ok": chars > 0, "error": None}
    except Exception as error:
        return {"path": str(path), "pages": None, "text_chars": 0, "ok": False, "error": str(error)[:300]}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="F09.7 pilot PDF text extraction check")
    parser.add_argument("--manifest", type=Path, default=Path("data/index/manifest.sqlite3"))
    parser.add_argument("--doc-ids", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("eval/f09.7-text-check.json"))
    args = parser.parse_args()
    wanted = [ln.strip() for ln in args.doc_ids.read_text().splitlines() if ln.strip()]
    results = []
    with Manifest(args.manifest) as manifest:
        for doc_id in wanted:
            row = manifest.get(doc_id)
            if row is None:
                results.append({"doc_id": doc_id, "status": "missing", "ok": False})
                continue
            entry = {"doc_id": doc_id, "doc_type": row["doc_type"], "status": row["status"]}
            if row["status"] == IngestStatus.DOWNLOADED.value and row["local_path"]:
                entry.update(check_file(Path(row["local_path"])))
            else:
                entry.update({"pages": None, "text_chars": 0, "ok": False, "error": "not downloaded", "path": row["local_path"]})
            results.append(entry)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2))
    ok = sum(1 for r in results if r.get("ok"))
    print(f"text check: {ok}/{len(results)} ok -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
