"""Tests for the plan-documents RAG: chunking, retrieval, scoring, the AWS backends (stubbed) and the copilot tool."""
import json
import re

import rag_eval
from rag.chunking import chunk_all, count_tokens, fixed_chunks, heading_chunks, load_docs
from rag.generation import NOT_FOUND, BedrockGenerator, FakeGenerator
from rag.retrieval import BM25Retriever, KnowledgeBaseRetriever

DOCS = load_docs()


def test_every_evidence_phrase_exists_in_the_documents():
    # If a document is edited and an expected passage disappears, the eval would silently score 0 for that case.
    corpus = re.sub(r"\s+", " ", " ".join(DOCS.values()).lower())
    for case in rag_eval.load_cases():
        for phrase in case["evidence"]:
            assert re.sub(r"\s+", " ", phrase.lower()) in corpus, (case["id"], phrase)


def test_heading_chunks_carry_title_and_heading_and_keep_tables_whole():
    chunks = heading_chunks("appeals_and_grievances.md", DOCS["appeals_and_grievances.md"])
    table = next(c for c in chunks if c.heading == "How long a decision takes")
    assert table.text.startswith("ClaimStream Health: Appeals and Grievances > How long a decision takes")
    assert "| Urgent" in table.text and "| Post-service" in table.text  # the whole table in one chunk


def test_fixed_chunks_overlap_and_cover_the_text():
    text = DOCS["gold_ppo_benefits_2026.md"]
    chunks = fixed_chunks("x.md", text, size=100, overlap=20)
    assert len(chunks) > 3
    first_words, second_words = chunks[0].text.split(), chunks[1].text.split()
    assert first_words[-1] in second_words  # the overlap repeats the end of one window at the start of the next
    assert chunks[-1].text.split()[-1] == text.split()[-1]  # nothing dropped at the end


def test_token_estimate_is_about_four_characters():
    assert count_tokens("a" * 400) == 100


def test_bm25_finds_exact_terms_first():
    retriever = BM25Retriever(chunk_all("heading", 400))
    top = retriever.retrieve("What does PRIOR_AUTH_REQUIRED mean?", k=1)[0]
    assert top.id == "claim_reason_codes.md#prior-auth-required"


def test_retrieval_quality_gate_for_the_default_setting():
    # Real measurement (BM25 is deterministic): the default heading/400, k=3 setting must keep recall@3 >= 90%.
    rows = rag_eval.run(rag_eval.load_cases(), BM25Retriever(chunk_all("heading", 400)), None, 3)
    assert rag_eval.summarize(rows)["recall_at_k"] >= 0.9


def _case(**kw):
    base = {"id": "t", "category": "t", "question": "q", "evidence": ["$50"], "must_mention": ["$50"],
            "must_not_say": [], "expect_not_found": False}
    return {**base, **kw}


def test_answer_scoring_catches_invented_numbers_and_bad_citations():
    all_chunks = chunk_all("heading", 400)
    chunks = [c for c in all_chunks if c.heading in ("Copays", "Visit limits")]  # 2 chunks; $50 is in Copays
    s = rag_eval.score_answer(_case(), chunks, "The copay is $50 [1], or $999 [7].")
    assert s["invented_numbers"] == ["999"] and not s["grounded"]
    assert not s["cited"]  # [7] does not exist when only 2 chunks were given


def test_not_found_cases_must_refuse_and_not_guess():
    case = _case(expect_not_found=True, must_not_say=["$25"], must_mention=[], evidence=[])
    assert rag_eval.score_answer(case, [], NOT_FOUND)["correct"]
    assert not rag_eval.score_answer(case, [], "A dental cleaning is $25.")["correct"]


def test_knowledge_base_results_are_mapped_to_chunks():
    calls = []

    class Stub:
        def retrieve(self, **kw):
            calls.append(kw)
            return {"retrievalResults": [
                {"content": {"text": "Standard requests are decided within 15 days."},
                 "location": {"s3Location": {"uri": "s3://bucket/plan-docs/prior_authorization.md"}}, "score": 0.71}]}

    kb = KnowledgeBaseRetriever(kb_id="KB123", client=Stub())
    chunks = kb.retrieve("how long for prior auth", k=4)
    assert calls[0]["knowledgeBaseId"] == "KB123"
    assert calls[0]["retrievalConfiguration"]["vectorSearchConfiguration"]["numberOfResults"] == 4
    assert chunks[0].doc == "prior_authorization.md" and "15 days" in chunks[0].text


def test_bedrock_generator_sends_sources_and_reports_real_usage():
    sent = []

    class Stub:
        def converse(self, **kw):
            sent.append(kw)
            return {"output": {"message": {"content": [{"text": "The specialist copay is $50 [1]."}]}},
                    "usage": {"inputTokens": 512, "outputTokens": 14}}

    gen = BedrockGenerator(model_id="m", client=Stub())
    chunks = chunk_all("heading", 400)[:1]
    out = gen.answer("specialist copay?", chunks)
    assert out == {"answer": "The specialist copay is $50 [1].", "input_tokens": 512, "output_tokens": 14}
    assert "[1] (" in sent[0]["messages"][0]["content"][0]["text"]
    assert sent[0]["inferenceConfig"]["temperature"] == 0


def test_fake_generator_runs_the_whole_eval(tmp_path, monkeypatch):
    monkeypatch.setattr(rag_eval, "RUNS", tmp_path)
    assert rag_eval.main([]) == 0
    saved = json.loads(next(tmp_path.glob("rag-*.json")).read_text())
    assert saved["summary"]["cases"] == len(rag_eval.load_cases())
    assert FakeGenerator().answer("zzz", [])["answer"] == NOT_FOUND


def test_sweep_shows_the_chunking_tradeoff(tmp_path, monkeypatch):
    monkeypatch.setattr(rag_eval, "RUNS", tmp_path)
    _, results = rag_eval.sweep(rag_eval.load_cases())
    by = {(r["chunker"], r["size"], r["k"]): r for r in results}
    # More retrieved text costs more tokens; tiny fixed windows lose recall.
    assert by[("fixed", 300, 3)]["avg_context_tokens"] > by[("heading", 400, 3)]["avg_context_tokens"]
    assert by[("fixed", 80, 1)]["recall_at_k"] < by[("heading", 400, 1)]["recall_at_k"]


def test_copilot_plan_documents_tool_returns_sources():
    import claims_agent

    out = json.loads(claims_agent.search_plan_documents.invoke({"query": "How long do I have to file an appeal?"}))
    assert any(r["source"] == "appeals_and_grievances.md" and "180 days" in r["text"] for r in out)
    import os
    if os.getenv("COPILOT_PLAN_DOCS") != "1":  # off by default, so the golden-set baseline is unchanged
        assert claims_agent.search_plan_documents not in claims_agent.TOOLS
