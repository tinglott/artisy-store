#!/usr/bin/env python3
"""JobCompass nightly ingest — GitHub Actions version (no server, no Postgres).

Runs the same connectors as the FastAPI backend (USAJOBS + CareerOneStop/NLx;
Monster and Indeed return [] without their tokens/flags), embeds each listing
with BAAI/bge-small-en-v1.5, and writes jobs.json next to this script. The
static website page (jobcompass/index.html) searches that JSON in the browser:
instant keyword search, plus lazy semantic re-ranking with the same model via
transformers.js.

Keys come from repo secrets (USAJOBS_API_KEY, USAJOBS_EMAIL, COS_USER_ID,
COS_TOKEN). With no keys configured, the connectors return [] and this script
writes an empty-but-valid jobs.json — the page then shows "listings on their
way". Nothing secret is ever written to jobs.json.

Saved searches are the same four as the original app's nightly job:
nurse, teacher, customer service, information technology (national).
"""
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAVED = [("nurse", ""), ("teacher", ""), ("customer service", ""), ("information technology", "")]
MAX_JOBS = 500
OUT = HERE / "jobs.json"

sys.path.insert(0, str(HERE))
from connectors import ALL  # noqa: E402


def main():
    report = {}
    seen, jobs = set(), []
    for keyword, location in SAVED:
        for name, fn in ALL.items():
            try:
                rows = fn(keyword, location) or []
            except Exception as e:
                report[f"{name}:{keyword}"] = f"error: {e}"
                continue
            report[f"{name}:{keyword}"] = len(rows)
            for j in rows:
                key = (j.get("source"), j.get("source_id"))
                if key in seen:
                    continue
                seen.add(key)
                jobs.append(j)
    # Newest first, cap the file size.
    jobs.sort(key=lambda j: j.get("posted_at") or "", reverse=True)
    jobs = jobs[:MAX_JOBS]
    # Embed (only when there is something to embed).
    if jobs:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer(os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5"))
        texts = [
            f"{j['title']}. {j.get('company') or ''}. {(j.get('description') or '')[:1500]}"
            for j in jobs
        ]
        vecs = model.encode(texts, normalize_embeddings=True)
        for j, v in zip(jobs, vecs):
            j["embedding"] = [round(float(x), 4) for x in v]
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "count": len(jobs),
        "jobs": jobs,
    }
    OUT.write_text(json.dumps(payload))
    print(json.dumps({"count": len(jobs), "report": report}, indent=2))


if __name__ == "__main__":
    main()
