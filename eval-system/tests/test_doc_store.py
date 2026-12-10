import boto3
from moto import mock_aws

from evalsys.doc_store import LocalDocStore, S3DocStore
from evalsys.load_docs import load


def test_local_store_has_three_policies():
    store = LocalDocStore()
    assert store.list_ids() == ["POL-001", "POL-002", "POL-003"]
    assert "CO-197" in store.read("POL-002")


@mock_aws
def test_upload_then_read_back_from_s3():
    s3 = S3DocStore("claims-policy-docs", client=boto3.client("s3", region_name="us-east-1"))
    assert load(s3, LocalDocStore()) == ["POL-001", "POL-002", "POL-003"]
    assert s3.list_ids() == ["POL-001", "POL-002", "POL-003"]
    assert s3.read("POL-003") == LocalDocStore().read("POL-003")
