"""Step 2. Where the policy documents live.

Two stores with the same two methods (list_ids, read):
  LocalDocStore: a folder on disk (fast, offline, used by default)
  S3DocStore:    an S3 bucket (local S3 on :5000 today, real AWS later)
EVAL_DOC_STORE=local|s3 picks one, so the rest of the code never knows which.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol

DEFAULT_BUCKET = "claims-policy-docs"
DEFAULT_DIR = Path(__file__).resolve().parent.parent / "docs" / "policies"


class DocStore(Protocol):
    def list_ids(self) -> list[str]: ...
    def read(self, doc_id: str) -> str: ...


class LocalDocStore:
    def __init__(self, folder: Path | str = DEFAULT_DIR) -> None:
        self.folder = Path(folder)

    def list_ids(self) -> list[str]:
        return sorted(p.stem for p in self.folder.glob("*.md"))

    def read(self, doc_id: str) -> str:
        return (self.folder / f"{doc_id}.md").read_text(encoding="utf-8")


class S3DocStore:
    def __init__(self, bucket: str = DEFAULT_BUCKET, client=None) -> None:
        if client is None:
            import boto3
            # AWS_ENDPOINT_URL=http://localhost:5000 points boto3 at local S3; unset means real AWS.
            client = boto3.client("s3", endpoint_url=os.getenv("AWS_ENDPOINT_URL"))
        self.bucket = bucket
        self.s3 = client

    def list_ids(self) -> list[str]:
        resp = self.s3.list_objects_v2(Bucket=self.bucket, Prefix="policies/")
        keys = [o["Key"] for o in resp.get("Contents", [])]
        return sorted(Path(k).stem for k in keys if k.endswith(".md"))

    def read(self, doc_id: str) -> str:
        obj = self.s3.get_object(Bucket=self.bucket, Key=f"policies/{doc_id}.md")
        return obj["Body"].read().decode("utf-8")


def get_doc_store() -> DocStore:
    kind = os.getenv("EVAL_DOC_STORE", "local")
    if kind == "local":
        return LocalDocStore()
    if kind == "s3":
        return S3DocStore(os.getenv("EVAL_DOC_BUCKET", DEFAULT_BUCKET))
    raise ValueError(f"EVAL_DOC_STORE must be 'local' or 's3', got {kind!r}")
