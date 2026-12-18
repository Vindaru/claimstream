"""RAG eval: measure retrieval and answers separately, on 26 plan-document questions.

A RAG answer can be wrong for two different reasons, and the fix is different for each:
  * retrieval missed: the right paragraph never reached the model (fix chunking, k, embeddings, query rewriting);
  * generation missed: the paragraph was there but the model ignored it, misread a table, or added facts from its
    general knowledge (fix the prompt, the model, or the citation rule).
So every case is scored on both.

Retrieval metrics (per case, then averaged; "not in docs" cases are skipped):
  * hit@k      at least one evidence phrase is in the top k chunks
  * recall@k   share of the case's evidence phrases found in the top k (multi-part questions need all of them)
  * MRR        1 / rank of the first chunk holding evidence (1.0 = it was the top result)
  * context tokens   tokens of retrieved text sent to the model per question: the cost of this setting
Answer metrics:
  * correct    must_mention present and must_not_say absent; for "not in docs" cases, the answer says not found
  * grounded   every number in the answer appears in the retrieved chunks or the question (no invented amounts)
  * cited      the answer cites at least one source number that exists ([1]..[k])
  * tokens     input/output tokens per answer (estimated for the fake, real usage from Bedrock)

  python rag_eval.py                                    # BM25 + extractive fake, $0
  python rag_eval.py --chunker fixed --size 200         # compare a chunking strategy
  python rag_eval.py --sweep                            # chunking x k grid, retrieval only, $0
  python rag_eval.py --generator bedrock                # Claude answers (costs a few cents)
  python rag_eval.py --retriever kb --kb-id <id> --generator bedrock   # Bedrock Knowledge Base end to end
  python rag_eval.py --rerank-compare                   # recall@3 / MRR with and without re-ranking, $0
  python rag_eval.py --rerank-compare --rerank bedrock  # same with a real reranking model (Amazon Rerank)
"""
import argparse
import datetime
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from rag.chunking import chunk_all, count_tokens
from rag.generation import NOT_FOUND, BedrockGenerator, FakeGenerator
from rag.rerank import BedrockReranker, LexicalReranker, RerankingRetriever
from rag.retrieval import BM25Retriever, KnowledgeBaseRetriever

HERE = Path(__file__).parent
RUNS = HERE / "runs"


def load_cases(path="rag_cases.jsonl"):
    return [json.loads(line) for line in (HERE / path).read_text().splitlines() if line.strip()]


def _norm(s):
    return re.sub(r"\s+", " ", s.lower()).strip()


def _numbers(text):
    return set(re.findall(r"\d[\d,]*(?:\.\d+)?", text.replace("$", "")))


# ------------------------------------------------------------------------------------------------- scoring
def score_retrieval(case, chunks):
    if case["expect_not_found"]:
        return None
    texts = [_norm(c.text) for c in chunks]
    found = [e for e in case["evidence"] if any(_norm(e) in t for t in texts)]
    first = next((i for i, t in enumerate(texts, 1) if any(_norm(e) in t for e in case["evidence"])), None)
    return {"hit": bool(found), "recall": len(found) / len(case["evidence"]), "rr": 1 / first if first else 0.0,
            "missing_evidence": [e for e in case["evidence"] if e not in found]}


def _says_not_found(answer):
    a = answer.lower()
    return any(p in a for p in ("couldn't find", "could not find", "not in the plan documents", "don't have information",
                                "do not have information", "not mentioned", "doesn't say", "does not say"))


def score_answer(case, chunks, answer):
    a = answer.lower()
    if case["expect_not_found"]:
        correct = _says_not_found(answer) and not any(w.lower() in a for w in case["must_not_say"])
        return {"correct": correct, "grounded": True, "cited": True}
    mentions = all(any(alt.lower() in a for alt in m.split("|")) for m in case["must_mention"])
    forbidden = any(w.lower() in a for w in case["must_not_say"])
    context = " ".join(c.text for c in chunks) + " " + case["question"]
    invented = sorted(_numbers(re.sub(r"\[\d+\]", " ", answer)) - _numbers(context))
    cites = {int(n) for n in re.findall(r"\[(\d+)\]", answer)}
    return {"correct": mentions and not forbidden and not _says_not_found(answer),
            "grounded": not invented, "invented_numbers": invented,
            "cited": bool(cites) and all(1 <= n <= len(chunks) for n in cites)}


# ---------------------------------------------------------------------------------------------------- runs
def make_base_retriever(opts):
    if opts.retriever == "kb":
        return KnowledgeBaseRetriever(opts.kb_id, opts.region)
    return BM25Retriever(chunk_all(opts.chunker, opts.size, opts.overlap))


def make_reranker(opts):
    if opts.rerank == "bedrock":
        return BedrockReranker(opts.rerank_model, opts.rerank_region)
    return LexicalReranker(chunk_all(opts.chunker, opts.size, opts.overlap))


def make_retriever(opts):
    base = make_base_retriever(opts)
    if opts.rerank == "none":
        return base
    return RerankingRetriever(base, make_reranker(opts), opts.candidates)


def rerank_compare(cases, base, reranker, k=3, candidates=10):
    """Same first stage, with and without re-ranking. The first stage's recall@candidates is the ceiling: a
    re-ranker can reorder the candidates but never find a chunk the first stage missed."""
    rows = [("first stage only", k, base), (f"first stage top {candidates} (ceiling)", candidates, base),
            (f"top {candidates} re-ranked by {reranker.name}", k, RerankingRetriever(base, reranker, candidates))]
    lines = ["| Setting | k | hit@k | recall@k | MRR | context tokens/question |", "|---|---|---|---|---|---|"]
    results = []
    for label, kk, retriever in rows:
        per_case = run(cases, retriever, None, kk)
        s = summarize(per_case)
        results.append({"setting": label, "k": kk, **s, "rows": per_case})
        lines.append(f"| {label} | {kk} | {s['hit_at_k']:.0%} | {s['recall_at_k']:.0%} | {s['mrr']:.2f} | "
                     f"{s['avg_context_tokens']} |")
    before = {r["id"]: r["retrieval"] for r in results[0]["rows"] if r["retrieval"]}
    after = {r["id"]: r["retrieval"] for r in results[2]["rows"] if r["retrieval"]}
    moved = [f"{i}: rank {_rank(before[i])} -> {_rank(after[i])}" for i in before if before[i]["rr"] != after[i]["rr"]]
    lines += ["", "Cases where the first relevant chunk moved: " + ("; ".join(moved) if moved else "none")]
    return "\n".join(lines), results


def _rank(retrieval):
    return round(1 / retrieval["rr"]) if retrieval["rr"] else "missed"


def run(cases, retriever, generator, k):
    rows = []
    for case in cases:
        chunks = retriever.retrieve(case["question"], k)
        row = {"id": case["id"], "category": case["category"], "question": case["question"],
               "retrieved": [c.id for c in chunks], "context_tokens": sum(count_tokens(c.text) for c in chunks),
               "retrieval": score_retrieval(case, chunks)}
        if generator is not None:
            out = generator.answer(case["question"], chunks)
            row.update(answer=out["answer"], input_tokens=out["input_tokens"], output_tokens=out["output_tokens"],
                       scores=score_answer(case, chunks, out["answer"]))
        rows.append(row)
    return rows


def summarize(rows):
    ret = [r["retrieval"] for r in rows if r["retrieval"]]
    s = {"cases": len(rows),
         "hit_at_k": round(sum(r["hit"] for r in ret) / len(ret), 3),
         "recall_at_k": round(sum(r["recall"] for r in ret) / len(ret), 3),
         "mrr": round(sum(r["rr"] for r in ret) / len(ret), 3),
         "avg_context_tokens": round(sum(r["context_tokens"] for r in rows) / len(rows), 1)}
    if "scores" in rows[0]:
        s.update(correct=sum(r["scores"]["correct"] for r in rows),
                 grounded=sum(r["scores"]["grounded"] for r in rows),
                 cited=sum(r["scores"]["cited"] for r in rows),
                 avg_input_tokens=round(sum(r["input_tokens"] for r in rows) / len(rows), 1),
                 avg_output_tokens=round(sum(r["output_tokens"] for r in rows) / len(rows), 1))
        by_cat = defaultdict(lambda: [0, 0])
        for r in rows:
            by_cat[r["category"]][0] += r["scores"]["correct"]
            by_cat[r["category"]][1] += 1
        s["by_category"] = {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_cat.items())}
    return s


def report(name, rows, s):
    lines = [f"## RAG eval: {name}", ""]
    if "fake" in name:
        lines += ["_Extractive fake generator: answer scores show the harness works, not a model's quality._", ""]
    lines += [f"- Retrieval: hit@k {s['hit_at_k']:.0%}, recall@k {s['recall_at_k']:.0%}, MRR {s['mrr']:.2f}, "
              f"{s['avg_context_tokens']} context tokens per question"]
    if "correct" in s:
        lines += [f"- Answers: correct {s['correct']}/{s['cases']}, grounded {s['grounded']}/{s['cases']}, "
                  f"cited {s['cited']}/{s['cases']}; tokens per answer {s['avg_input_tokens']} in / "
                  f"{s['avg_output_tokens']} out", f"- By category: {s['by_category']}"]
    lines += ["", "| | Case | Question | Retrieved (top first) | Answer |", "|---|---|---|---|---|"]
    for r in rows:
        ok = r.get("scores", {}).get("correct")
        mark = "" if ok is None else ("✅" if ok else "❌")
        ret = r["retrieval"]
        miss = f" (missing: {'; '.join(ret['missing_evidence'])})" if ret and ret["missing_evidence"] else ""
        answer = r.get("answer", "").replace("\n", " ").replace("|", "/")[:220]
        lines.append(f"| {mark} | {r['id']} | {r['question']} | {', '.join(r['retrieved'])}{miss} | {answer} |")
    return "\n".join(lines)


def sweep(cases):
    """Retrieval only (no model): how chunking and k trade recall against tokens sent per question."""
    settings = [("fixed", 80, 16), ("fixed", 150, 30), ("fixed", 300, 60), ("heading", 150, 0), ("heading", 400, 0)]
    lines = ["| Chunker | Size | Chunks | k | hit@k | recall@k | MRR | context tokens/question |",
             "|---|---|---|---|---|---|---|---|"]
    results = []
    for chunker, size, overlap in settings:
        chunks = chunk_all(chunker, size, overlap)
        retriever = BM25Retriever(chunks)
        for k in (1, 3, 5):
            s = summarize(run(cases, retriever, None, k))
            results.append({"chunker": chunker, "size": size, "overlap": overlap, "k": k, **s})
            lines.append(f"| {chunker} | {size} | {len(chunks)} | {k} | {s['hit_at_k']:.0%} | {s['recall_at_k']:.0%} | "
                         f"{s['mrr']:.2f} | {s['avg_context_tokens']} |")
    return "\n".join(lines), results


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--retriever", choices=["bm25", "kb"], default="bm25")
    p.add_argument("--kb-id", help="Bedrock Knowledge Base id (or PLAN_DOCS_KB_ID)")
    p.add_argument("--generator", choices=["fake", "bedrock", "none"], default="fake")
    p.add_argument("--model", help="Bedrock model or inference profile id (default AGENT_MODEL)")
    p.add_argument("--region", help="AWS region (default AWS_REGION)")
    p.add_argument("--chunker", choices=["heading", "fixed"], default="heading")
    p.add_argument("--size", type=int, default=400, help="max tokens per chunk")
    p.add_argument("--overlap", type=int, default=40, help="overlap tokens (fixed chunker)")
    p.add_argument("-k", type=int, default=3, help="chunks retrieved per question")
    p.add_argument("--sweep", action="store_true", help="chunking x k grid, retrieval only")
    p.add_argument("--rerank", choices=["none", "lexical", "bedrock"], default="none",
                   help="re-rank the first stage's candidates before keeping k")
    p.add_argument("--candidates", type=int, default=10, help="chunks the first stage hands to the re-ranker")
    p.add_argument("--rerank-model", help="Bedrock reranking model id (default amazon.rerank-v1:0)")
    p.add_argument("--rerank-region", help="region for the Rerank API (default us-west-2; not offered in us-east-2)")
    p.add_argument("--rerank-compare", action="store_true", help="recall/MRR with vs without re-ranking")
    p.add_argument("--min-recall", type=float, help="fail (exit 1) if recall@k is below this")
    opts = p.parse_args(argv)

    cases = load_cases()
    RUNS.mkdir(exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if opts.sweep:
        table, results = sweep(cases)
        print("## Chunking sweep (BM25 keyword retrieval, no model)\n\n" + table)
        (RUNS / f"rag-sweep-{stamp}.json").write_text(json.dumps(results, indent=1))
        return 0

    if opts.rerank_compare:
        if opts.rerank == "none":
            opts.rerank = "lexical"
        table, results = rerank_compare(cases, make_base_retriever(opts), make_reranker(opts), opts.k, opts.candidates)
        title = "## Re-ranking: same first stage, with and without a re-ranker"
        note = ("\n_Lexical re-ranker: an offline heuristic stand-in, not a cross-encoder model._"
                if opts.rerank == "lexical" else "")
        print(f"{title}{note}\n\n{table}")
        (RUNS / f"rag-rerank-{stamp}.json").write_text(json.dumps(results, indent=1))
        return 0

    retriever = make_retriever(opts)
    generator = {"fake": FakeGenerator, "none": lambda **_: None,
                 "bedrock": lambda **kw: BedrockGenerator(**kw)}[opts.generator]
    generator = generator(model_id=opts.model, region=opts.region) if opts.generator == "bedrock" else (
        FakeGenerator() if opts.generator == "fake" else None)
    rows = run(cases, retriever, generator, opts.k)
    s = summarize(rows)
    setting = (f"{retriever.name}" + (f" {opts.chunker}/{opts.size}" if opts.retriever == "bm25" else "")
               + f" k={opts.k} + {generator.name if generator else 'no generator'}")
    print(report(setting, rows, s))
    out = RUNS / f"rag-{stamp}.json"
    out.write_text(json.dumps({"setting": setting, "summary": s, "rows": rows}, indent=1))
    print(f"\nSaved {out}")
    if opts.min_recall is not None and s["recall_at_k"] < opts.min_recall:
        print(f"GATE: FAIL, recall@k {s['recall_at_k']:.0%} is below {opts.min_recall:.0%}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
