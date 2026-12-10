"""Step 2. Upload docs/policies/*.md to the S3 bucket.

    AWS_ENDPOINT_URL=http://localhost:5000 python -m evalsys.load_docs
"""
from __future__ import annotations

import contextlib
import os

from evalsys.doc_store import DEFAULT_BUCKET, LocalDocStore, S3DocStore


def load(store: S3DocStore, source: LocalDocStore) -> list[str]:
    with contextlib.suppress(store.s3.exceptions.BucketAlreadyOwnedByYou):
        store.s3.create_bucket(Bucket=store.bucket)
    ids = source.list_ids()
    for doc_id in ids:
        store.s3.put_object(Bucket=store.bucket, Key=f"policies/{doc_id}.md",
                            Body=source.read(doc_id).encode("utf-8"))
    return ids


if __name__ == "__main__":
    os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
    uploaded = load(S3DocStore(os.getenv("EVAL_DOC_BUCKET", DEFAULT_BUCKET)), LocalDocStore())
    print(f"uploaded {len(uploaded)} docs: {', '.join(uploaded)}")
