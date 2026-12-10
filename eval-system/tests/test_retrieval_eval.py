from evalsys.doc_store import LocalDocStore
from evalsys.retrieval_eval import evaluate, load_questions, report, sweep
from evalsys.retriever import Retriever

QUESTIONS = load_questions()


def test_question_set_covers_every_policy_and_no_policy_cases():
    docs = {q["expected_doc"] for q in QUESTIONS}
    assert docs == {"POL-001", "POL-002", "POL-003", None} and len(QUESTIONS) >= 40


def test_retrieval_floors():
    m = evaluate(Retriever(LocalDocStore()), QUESTIONS)
    assert m.recall_at_1 >= 0.95 and m.recall_at_3 == 1.0 and m.mrr >= 0.95
    assert m.abstain == 1.0                      # never pick a policy for a question none answers
    assert m.answered_at_threshold >= 0.85


def test_sweep_trades_answers_for_abstentions():
    rows = sweep(Retriever(LocalDocStore()), QUESTIONS)
    answered = [a for _, a, _ in rows]
    abstained = [b for _, _, b in rows]
    assert answered == sorted(answered, reverse=True) and abstained == sorted(abstained)


def test_report_mentions_the_chosen_minimum():
    assert "(chosen)" in report() and "recall@1" in report()
