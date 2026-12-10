"""Plan 2.5. Retrieval metrics over many phrasings, not just the crew's own queries.

    python -m evalsys.retrieval_eval            # metrics + threshold sweep -> reports/retrieval.md

Metrics, for questions a policy answers:
  recall@1  the right policy is the top hit            (what the crew uses)
  recall@3  the right policy is in the top 3
  MRR       mean reciprocal rank: 1 for first, 1/2 for second, ..., 0 if missing
And for questions no policy answers:
  abstain   no hit clears the relevance minimum, so the claim goes to a person

The sweep shows how the minimum relevance score trades correct answers against correct abstentions,
which is how crew.MIN_RELEVANCE was chosen.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from evalsys.crew import MIN_RELEVANCE
from evalsys.doc_store import DocStore, LocalDocStore
from evalsys.retriever import Retriever

QUESTIONS = Path(__file__).resolve().parent.parent / "data" / "retrieval_questions.jsonl"
REPORT = Path(__file__).resolve().parent.parent / "reports" / "retrieval.md"


@dataclass(frozen=True)
class RetrievalMetrics:
    answerable: int
    unanswerable: int
    recall_at_1: float
    recall_at_3: float
    mrr: float
    abstain: float              # share of unanswerable questions correctly given no policy
    answered_at_threshold: float  # share of answerable questions whose right policy clears the minimum
    misses: list[str]


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def evaluate(retriever: Retriever, questions: list[dict], min_score: float = MIN_RELEVANCE) -> RetrievalMetrics:
    r1 = r3 = rr = ok_at_t = abstain = 0.0
    answerable = [q for q in questions if q["expected_doc"]]
    unanswerable = [q for q in questions if not q["expected_doc"]]
    misses = []
    for q in answerable:
        hits = retriever.search(q["question"], top_k=3)
        ranked = [h.doc_id for h in hits]
        if ranked[:1] == [q["expected_doc"]]:
            r1 += 1
            if hits[0].score >= min_score:
                ok_at_t += 1
        if q["expected_doc"] in ranked:
            r3 += 1
            rr += 1 / (ranked.index(q["expected_doc"]) + 1)
        if ranked[:1] != [q["expected_doc"]] or hits[0].score < min_score:
            misses.append(f"{q['question']!r}: expected {q['expected_doc']}, got "
                          f"{[(h.doc_id, h.score) for h in hits] or 'nothing'}")
    for q in unanswerable:
        hits = retriever.search(q["question"], top_k=1)
        if not hits or hits[0].score < min_score:
            abstain += 1
        else:
            misses.append(f"{q['question']!r}: expected no policy, got {hits[0].doc_id} ({hits[0].score})")
    n, m = max(len(answerable), 1), max(len(unanswerable), 1)
    return RetrievalMetrics(len(answerable), len(unanswerable), r1 / n, r3 / n, rr / n, abstain / m,
                            ok_at_t / n, misses)


def sweep(retriever: Retriever, questions: list[dict],
          thresholds: tuple[float, ...] = (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0)) -> list[tuple[float, float, float]]:
    """For each minimum score: share of answerable questions still answered right, share of others abstained."""
    rows = []
    for t in thresholds:
        m = evaluate(retriever, questions, t)
        rows.append((t, m.answered_at_threshold, m.abstain))
    return rows


def report(store: DocStore | None = None) -> str:
    retriever, questions = Retriever(store or LocalDocStore()), load_questions()
    m = evaluate(retriever, questions)
    lines = [
        "# Retrieval metrics (BM25 over the policy docs)", "",
        f"{m.answerable} questions a policy answers, {m.unanswerable} it does not. "
        f"Minimum relevance score: {MIN_RELEVANCE}.", "",
        "| metric | value |", "|---|---|",
        f"| recall@1 | {m.recall_at_1:.0%} |", f"| recall@3 | {m.recall_at_3:.0%} |", f"| MRR | {m.mrr:.2f} |",
        f"| answered correctly at the minimum | {m.answered_at_threshold:.0%} |",
        f"| abstained correctly (no policy) | {m.abstain:.0%} |", "",
        "## Minimum relevance sweep", "",
        "Why not 1.5, which answers a few more: abstaining sends the claim to a person (cheap), while a",
        "wrong policy means a wrongful denial (costly). The crew's query for CLM-6029 (office visit) also",
        "scores a coincidental 1.63, so 1.5 would deny it again. The misses below are keyword-search limits",
        "(code lookups, category words) for the embedding retriever to beat (plan 4.5).", "",
        "| minimum score | answered correctly | abstained correctly |",
        "|---|---|---|",
        *[f"| {t}{' (chosen)' if t == MIN_RELEVANCE else ''} | {a:.0%} | {b:.0%} |"
          for t, a, b in sweep(retriever, questions)],
        "", "## Misses", "", *([f"- {x}" for x in m.misses] or ["None."]),
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    text = report()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(text)
    print(text)
    print(f"written to {REPORT}")
