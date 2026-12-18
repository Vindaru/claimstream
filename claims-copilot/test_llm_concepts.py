"""Tests for the hands-on LLM concepts: re-ranking, cosine traps, temperature, token counting and prompt caching.
AWS clients are stubbed, so these run offline and check the request shapes the real APIs need."""
import io
import json

import cosine_traps
import rag_eval
import temperature_check
import token_cost_check
from rag.chunking import Chunk, chunk_all
from rag.embeddings import BagOfWordsEmbedder, TitanEmbedder, cosine
from rag.generation import BedrockGenerator, FakeGenerator
from rag.rerank import BedrockReranker, LexicalReranker, RerankingRetriever
from rag.retrieval import BM25Retriever

CHUNKS = chunk_all("heading", 400, 0)


# ------------------------------------------------------------------------------------------------ re-ranking
class StubRerankClient:
    def __init__(self):
        self.calls = []

    def rerank(self, **kwargs):
        self.calls.append(kwargs)
        n = len(kwargs["sources"])
        # pretend the model likes the last candidate best
        return {"results": [{"index": i, "relevanceScore": i / n} for i in range(n)]}


def test_bedrock_reranker_sends_inline_text_and_reorders_by_score():
    client = StubRerankClient()
    reranker = BedrockReranker(region="us-west-2", client=client)
    out = reranker.rerank("What is my specialist copay?", CHUNKS[:5], 3)
    assert out == [CHUNKS[4], CHUNKS[3], CHUNKS[2]]
    call = client.calls[0]
    assert call["queries"] == [{"type": "TEXT", "textQuery": {"text": "What is my specialist copay?"}}]
    assert call["sources"][0]["inlineDocumentSource"]["textDocument"]["text"] == CHUNKS[0].text
    cfg = call["rerankingConfiguration"]["bedrockRerankingConfiguration"]
    assert cfg["numberOfResults"] == 3
    assert cfg["modelConfiguration"]["modelArn"] == "arn:aws:bedrock:us-west-2::foundation-model/amazon.rerank-v1:0"


def test_reranking_retriever_asks_the_first_stage_for_more_candidates():
    class Base:
        name = "base"

        def __init__(self):
            self.asked = None

        def retrieve(self, question, k):
            self.asked = k
            return CHUNKS[:k]

    base = Base()
    out = RerankingRetriever(base, LexicalReranker(CHUNKS), candidates=10).retrieve("deductible", 3)
    assert base.asked == 10 and len(out) == 3


def test_lexical_reranker_prefers_the_plan_year_asked_about():
    a = Chunk("a", "a.md", "", "Plan > Deductible\nThe 2026 individual deductible is $500.")
    b = Chunk("b", "b.md", "", "Plan > Deductible\nThe 2027 individual deductible is $750.")
    assert LexicalReranker([a, b]).rerank("What is the deductible in 2027?", [a, b], 1) == [b]


def test_rerank_compare_reports_the_ceiling_and_never_beats_it():
    cases = rag_eval.load_cases()
    _, results = rag_eval.rerank_compare(cases, BM25Retriever(CHUNKS), LexicalReranker(CHUNKS), k=3, candidates=10)
    first, ceiling, reranked = results
    assert ceiling["k"] == 10 and reranked["recall_at_k"] <= ceiling["recall_at_k"]
    assert first["avg_context_tokens"] < ceiling["avg_context_tokens"]


# ------------------------------------------------------------------------------------------------ cosine traps
def test_cosine_basics():
    assert round(cosine([1, 0], [1, 0]), 3) == 1.0 and cosine([1, 0], [0, 1]) == 0.0
    assert round(cosine({"a": 1.0}, {"a": 2.0}), 3) == 1.0


def test_negation_is_a_trap_for_bag_of_words():
    rows = cosine_traps.measure(cosine_traps.load_pairs(), BagOfWordsEmbedder(), 0.5)
    by_id = {r["id"]: r for r in rows}
    assert by_id["negation"]["verdict"] == "TRAP"  # "covered" vs "not covered" look alike
    assert by_id["para-appeal"]["verdict"] == "MISS"  # a paraphrase shares no words


def test_titan_embedder_request_shape():
    class Stub:
        def invoke_model(self, modelId, body):
            self.model, self.body = modelId, json.loads(body)
            return {"body": io.BytesIO(json.dumps({"embedding": [0.6, 0.8]}).encode())}

    stub = Stub()
    assert TitanEmbedder(client=stub).embed("hello") == [0.6, 0.8]
    assert stub.model == "amazon.titan-embed-text-v2:0" and stub.body["normalize"] is True


# ------------------------------------------------------------------------------------------------ temperature
def test_temperature_zero_is_repeatable_and_higher_temperature_varies():
    cases = [c for c in rag_eval.load_cases() if c["id"] in temperature_check.DEFAULT_CASES]
    results = temperature_check.check(cases, BM25Retriever(CHUNKS), lambda t: FakeGenerator(t, seed=7), [0.0, 1.0], 5)
    t0, t1 = results
    assert t0["avg_distinct"] == 1.0 and t0["consistency"] == 1.0 and not t0["flaky"]
    assert t1["avg_distinct"] > 1.0


def test_bedrock_generator_passes_the_temperature():
    class Stub:
        def converse(self, **kw):
            self.kw = kw
            return {"output": {"message": {"content": [{"text": "ok [1]"}]}}, "usage": {"inputTokens": 1, "outputTokens": 1}}

    stub = Stub()
    BedrockGenerator(client=stub, temperature=0.7).answer("q", CHUNKS[:1])
    assert stub.kw["inferenceConfig"]["temperature"] == 0.7


# ------------------------------------------------------------------------------------------------ tokens and caching
def test_count_tokens_uses_the_base_model_id_and_falls_back_to_converse():
    class Stub:
        def __init__(self, refuse):
            self.refuse, self.ids = refuse, []

        def count_tokens(self, modelId, input):
            self.ids.append(modelId)
            if self.refuse:
                raise RuntimeError("not supported")
            return {"inputTokens": len(input["converse"]["messages"][0]["content"][0]["text"])}

        def converse(self, modelId, inferenceConfig, messages):
            assert inferenceConfig["maxTokens"] == 1
            return {"usage": {"inputTokens": 42}}

    ok = Stub(refuse=False)
    assert token_cost_check.real_tokens(ok, "us.anthropic.claude-haiku-4-5-20251001-v1:0", "abcd") == (4, "CountTokens")
    assert ok.ids == ["anthropic.claude-haiku-4-5-20251001-v1:0"]
    tokens, how = token_cost_check.real_tokens(Stub(refuse=True), "us.x", "abcd")
    assert tokens == 42 and how.startswith("Converse usage")


def test_cache_mode_puts_a_cache_point_after_the_documents_and_reports_usage():
    class Stub:
        def __init__(self):
            self.n = 0

        def converse(self, **kw):
            assert kw["system"][-1] == {"cachePoint": {"type": "default"}}
            assert "Plan documents" in kw["system"][0]["text"]
            self.n += 1
            write, read = (4300, 0) if self.n == 1 else (0, 4300)
            return {"usage": {"inputTokens": 12, "outputTokens": 30, "cacheWriteInputTokens": write,
                              "cacheReadInputTokens": read}}

    table = token_cost_check.cache(Stub(), "model", calls=2, pause=0, copies=2)
    assert "| 1 | What is my specialist copay? | 12 | 4300 | 0 |" in table
    assert "| 2 | How many days do I have to file an appeal? | 12 | 0 | 4300 |" in table
