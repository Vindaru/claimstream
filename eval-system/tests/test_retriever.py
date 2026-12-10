import boto3
import pytest
from moto import mock_aws

from evalsys.doc_store import LocalDocStore, S3DocStore
from evalsys.load_docs import load
from evalsys.retriever import Retriever


@pytest.fixture(scope="module")
def retriever():
    return Retriever(LocalDocStore())


@pytest.mark.parametrize("question, expected", [
    ("MRI, no prior auth", "POL-002"),
    ("CT scan without precert", "POL-002"),
    ("member went to the ER for a cold", "POL-001"),
    ("22nd PT visit this year", "POL-003"),
    ("physical therapy visit limit", "POL-003"),
])
def test_top_hit_is_the_right_policy(retriever, question, expected):
    assert retriever.search(question)[0].doc_id == expected


def test_unrelated_question_finds_nothing(retriever):
    assert retriever.search("dental cleaning") == []


@mock_aws
def test_same_answer_when_docs_come_from_s3():
    s3 = S3DocStore("claims-policy-docs", client=boto3.client("s3", region_name="us-east-1"))
    load(s3, LocalDocStore())
    assert Retriever(s3).search("MRI, no prior auth")[0].doc_id == "POL-002"
